import asyncio
import json
import logging
import math
import os
import random
import secrets
import shutil
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, Generator
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

logger = logging.getLogger("marvel_auction")

ROOT = Path(__file__).resolve().parent
SOURCE_DATABASE = ROOT / "marvel_characters.db"
if os.environ.get("VERCEL"):
    # Vercel's project folder is read-only; /tmp is the only writable place.
    DATABASE = Path("/tmp/marvel_characters.db")
    if not DATABASE.exists() and SOURCE_DATABASE.exists():
        shutil.copy(SOURCE_DATABASE, DATABASE)
else:
    DATABASE = SOURCE_DATABASE
IMAGE_DIR = ROOT / "marvel_characters"
STATIC_DIR = ROOT / "static"
QUARTERS_PER_CRORE = 4
STARTING_BUDGET_QUARTERS = 120 * QUARTERS_PER_CRORE
BID_INCREMENT_QUARTERS = 1
TIER_BASE_PRICES_QUARTERS = {1: 8, 2: 4, 3: 2}
ECONOMY_VERSION = 2
MAX_PLAYERS_PER_ROOM = 10
MIN_PICKS_REQUIRED = 6
MAX_PICKS_ALLOWED = 10
character_tiers: dict[int, int] = {}


@contextmanager
def connect_db() -> Generator[sqlite3.Connection, None, None]:
    db = sqlite3.connect(DATABASE, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        db.execute("PRAGMA journal_mode = WAL")  # avoid "database is locked"
    except sqlite3.OperationalError:
        pass
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def initialize_database() -> None:
    with connect_db() as db:
        expected_columns = {
            "rooms": {
                "room_id", "host_player_id", "starting_budget", "timer_seconds", "shuffle",
                "character_limit", "status", "order_json", "current_index", "highest_bid",
                "highest_bidder", "deadline", "paused_remaining", "result_until", "current_result",
                "economy_version",
            },
            "room_players": {
                "room_id", "player_id", "name", "budget_remaining", "connected", "joined_at",
                "economy_version",
            },
            "room_results": {
                "id", "room_id", "player_id", "character_id", "character_name", "bid",
                "fame_score", "power_score", "created_at", "economy_version",
            },
        }
        existing = {
            row["name"]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        legacy_tables: dict[str, str] = {}
        now = time.time()  # Fix 5: defined unconditionally
        for table, expected in expected_columns.items():
            if table not in existing:
                continue
            columns = {
                row["name"] for row in db.execute(f'PRAGMA table_info("{table}")').fetchall()
            }
            if expected.issubset(columns):
                continue
            suffix = 1
            archive = f"legacy_{table}_backup"
            while archive in existing:
                suffix += 1
                archive = f"legacy_{table}_backup_{suffix}"
            db.execute(f'ALTER TABLE "{table}" RENAME TO "{archive}"')
            existing.add(archive)
            legacy_tables[table] = archive

        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                room_id TEXT PRIMARY KEY,
                host_player_id TEXT NOT NULL,
                starting_budget INTEGER NOT NULL,
                timer_seconds INTEGER NOT NULL,
                shuffle INTEGER NOT NULL DEFAULT 1,
                character_limit INTEGER,
                status TEXT NOT NULL DEFAULT 'lobby',
                order_json TEXT NOT NULL DEFAULT '[]',
                current_index INTEGER NOT NULL DEFAULT 0,
                highest_bid INTEGER NOT NULL DEFAULT 0,
                highest_bidder TEXT,
                deadline REAL,
                paused_remaining INTEGER,
                result_until REAL,
                current_result TEXT,
                economy_version INTEGER NOT NULL DEFAULT 2
            );
            CREATE TABLE IF NOT EXISTS room_players (
                room_id TEXT NOT NULL REFERENCES rooms(room_id) ON DELETE CASCADE,
                player_id TEXT NOT NULL,
                name TEXT NOT NULL,
                budget_remaining INTEGER NOT NULL,
                connected INTEGER NOT NULL DEFAULT 0,
                joined_at REAL NOT NULL,
                economy_version INTEGER NOT NULL DEFAULT 2,
                PRIMARY KEY (room_id, player_id)
            );
            CREATE TABLE IF NOT EXISTS room_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id TEXT NOT NULL REFERENCES rooms(room_id) ON DELETE CASCADE,
                player_id TEXT NOT NULL,
                character_id INTEGER NOT NULL,
                character_name TEXT NOT NULL,
                bid INTEGER NOT NULL,
                fame_score INTEGER NOT NULL,
                power_score INTEGER NOT NULL,
                created_at REAL NOT NULL,
                economy_version INTEGER NOT NULL DEFAULT 2
            );
            CREATE INDEX IF NOT EXISTS room_results_room_idx
                ON room_results(room_id, player_id);
            """
        )
        if "rooms" in legacy_tables:
            legacy_room_table = legacy_tables["rooms"]
            for row in db.execute(f'SELECT * FROM "{legacy_room_table}"').fetchall():
                old = dict(row)
                room_id = old.get("room_id")
                host_id = old.get("host_player_id") or old.get("host_id")
                if not room_id or not host_id:
                    continue
                timer_seconds = int(old.get("timer_seconds") or 15)
                db.execute(
                    "INSERT OR IGNORE INTO rooms "
                    "(room_id, host_player_id, starting_budget, timer_seconds, shuffle, "
                    "character_limit, status, order_json, current_index, highest_bid, "
                    "highest_bidder, deadline, paused_remaining, result_until, current_result, "
                    "economy_version) VALUES (?, ?, ?, ?, ?, ?, 'lobby', '[]', 0, 0, NULL, "
                    "NULL, NULL, NULL, NULL, ?)",
                    (
                        room_id,
                        host_id,
                        STARTING_BUDGET_QUARTERS,
                        timer_seconds,
                        int(old.get("shuffle") or 0),
                        old.get("character_limit"),
                        ECONOMY_VERSION,
                    ),
                )

        if "room_players" in legacy_tables:
            legacy_player_table = legacy_tables["room_players"]
            for row in db.execute(f'SELECT * FROM "{legacy_player_table}"').fetchall():
                old = dict(row)
                if not old.get("room_id") or not old.get("player_id") or not old.get("name"):
                    continue
                room = db.execute(
                    "SELECT starting_budget FROM rooms WHERE room_id=?", (old["room_id"],)
                ).fetchone()
                if room is None:
                    continue
                db.execute(
                    "INSERT OR IGNORE INTO room_players "
                    "(room_id, player_id, name, budget_remaining, connected, joined_at) "
                    "VALUES (?, ?, ?, ?, 0, ?)",
                    (
                        old["room_id"],
                        old["player_id"],
                        old["name"],
                        STARTING_BUDGET_QUARTERS,
                        now + (1 if old.get("is_host") else 2),
                    ),
                )
    refresh_character_tiers()


def refresh_character_tiers() -> None:
    global character_tiers
    with connect_db() as db:
        characters = [
            dict(row)
            for row in db.execute(
                "SELECT id, fame_score, power_score FROM characters"
            ).fetchall()
        ]
    ranked = sorted(
        characters,
        key=lambda character: (
            character["fame_score"] + character["power_score"],
            character["power_score"],
            character["fame_score"],
            character["id"],
        ),
        reverse=True,
    )
    count = len(ranked)
    character_tiers = {
        character["id"]: min(3, (rank * 3 // count) + 1)
        for rank, character in enumerate(ranked)
    } if count else {}


locks: dict[str, asyncio.Lock] = {}
connections: dict[str, dict[WebSocket, str]] = {}
timer_tasks: dict[str, asyncio.Task[None]] = {}
_meta_lock = asyncio.Lock()


def room_lock(room_id: str) -> asyncio.Lock:
    if room_id not in locks:
        locks[room_id] = asyncio.Lock()
    return locks[room_id]


def fetch_room(room_id: str) -> dict[str, Any] | None:
    with connect_db() as db:
        row = db.execute("SELECT * FROM rooms WHERE room_id = ?", (room_id,)).fetchone()
        return dict(row) if row else None


def fetch_character(character_id: int) -> dict[str, Any] | None:
    with connect_db() as db:
        row = db.execute(
            "SELECT id, name, alias, role, powers, fame_score, power_score, info "
            "FROM characters WHERE id = ?",
            (character_id,),
        ).fetchone()
        return dict(row) if row else None


def get_state(room_id: str, viewer_id: str | None = None) -> dict[str, Any] | None:
    room = fetch_room(room_id)
    if room is None:
        return None

    with connect_db() as db:
        players = [
            dict(row)
            for row in db.execute(
                "SELECT player_id, name, budget_remaining, connected "
                "FROM room_players WHERE room_id = ? ORDER BY joined_at",
                (room_id,),
            ).fetchall()
        ]
        results = [
            dict(row)
            for row in db.execute(
                "SELECT player_id, character_id, character_name, bid, fame_score, power_score "
                "FROM room_results WHERE room_id = ? ORDER BY id",
                (room_id,),
            ).fetchall()
        ]

    teams: dict[str, list[dict[str, Any]]] = {p["player_id"]: [] for p in players}
    for result in results:
        teams.setdefault(result["player_id"], []).append(result)
    for player in players:
        player["connected"] = bool(player["connected"])
        player["team"] = teams.get(player["player_id"], [])
        player["wins"] = len(player["team"])

    highest_bidder_name = next(
        (player["name"] for player in players if player["player_id"] == room["highest_bidder"]),
        None,
    )
    leaderboard = []
    for player in players:
        team = player["team"]
        best_pick = max(
            team,
            key=lambda pick: TIER_BASE_PRICES_QUARTERS[
                character_tiers.get(pick["character_id"], 3)
            ] / max(pick["bid"], 1),
            default=None,
        )
        leaderboard.append(
            {
                "name": player["name"],
                "power_score": sum(c["power_score"] for c in team),
                "fame_score": sum(c["fame_score"] for c in team),
                "wins": len(team),
                "best_value": (
                    {
                        "character_name": best_pick["character_name"],
                        "value": round(
                            TIER_BASE_PRICES_QUARTERS[
                                character_tiers.get(best_pick["character_id"], 3)
                            ] / max(best_pick["bid"], 1),
                            2,
                        ),
                    }
                    if best_pick
                    else None
                ),
            }
        )
    # Fix 10: qualified managers always rank above disqualified ones
    leaderboard.sort(
        key=lambda p: (p["wins"] >= MIN_PICKS_REQUIRED, p["power_score"], p["fame_score"]),
        reverse=True,
    )

    order = json.loads(room["order_json"])
    character = None
    if room["status"] in ("active", "paused") and room["current_index"] < len(order):
        character_data = fetch_character(order[room["current_index"]])
        if character_data:
            tier = character_tiers.get(character_data["id"], 3)
            character = {
                "id": character_data["id"],
                "name": character_data["name"],
                "alias": character_data["alias"],
                "role": character_data["role"],
                "powers": character_data["powers"],
                "info": character_data["info"],
                "tier": tier,
                "tier_label": f"Tier {tier}",
                "base_price_quarters": TIER_BASE_PRICES_QUARTERS[tier],
                "fame_score": character_data["fame_score"],
                "power_score": character_data["power_score"],
                "image": f"/images/{quote(character_data['name'])}",
            }

    public_players = [
        {
            "name": player["name"],
            "budget_remaining_quarters": player["budget_remaining"],
            "connected": player["connected"],
            "team": [
                {
                    "character_name": pick["character_name"],
                    "bid_quarters": pick["bid"],
                }
                for pick in player["team"]
            ],
            "wins": player["wins"],
            "is_host": player["player_id"] == room["host_player_id"],
            "is_current_bidder": player["player_id"] == room["highest_bidder"],
            "is_you": viewer_id is not None and player["player_id"] == viewer_id,  # Fix 1
        }
        for player in players
    ]

    result = json.loads(room["current_result"]) if room["current_result"] else None
    if result and result.get("type") == "sold" and "bid" in result:
        result["bid_quarters"] = result.pop("bid")

    viewer_wins = next(
        (p["wins"] for p in players if p["player_id"] == viewer_id), 0
    ) if viewer_id else 0
    viewer_at_max = viewer_wins >= MAX_PICKS_ALLOWED

    player_name_map = {p["player_id"]: p["name"] for p in players}
    all_results = [
        {
            "character_id": r["character_id"],
            "character_name": r["character_name"],
            "bid_quarters": r["bid"],
            "player_name": player_name_map.get(r["player_id"], "?"),
            "fame_score": r["fame_score"],
            "power_score": r["power_score"],
        }
        for r in results
    ]

    return {
        "room_id": room_id,
        "is_host": viewer_id == room["host_player_id"],
        "is_highest_bidder": viewer_id is not None and viewer_id == room["highest_bidder"],
        "viewer_wins": viewer_wins,
        "viewer_at_max": viewer_at_max,
        "starting_budget_quarters": room["starting_budget"],
        "timer_seconds": room["timer_seconds"],
        "status": room["status"],
        "players": public_players,
        "character": character,
        "highest_bid_quarters": room["highest_bid"],
        "highest_bidder_name": highest_bidder_name,
        "deadline": room["deadline"],
        "server_time": time.time(),
        "paused_remaining": room["paused_remaining"],
        "result": result,
        "leaderboard": leaderboard,
        "characters_remaining": max(0, len(order) - room["current_index"]),
        "characters_total": len(order),
        "all_results": all_results,
        "rules": {
            "min_picks": MIN_PICKS_REQUIRED,
            "max_picks": MAX_PICKS_ALLOWED,
            "max_players": MAX_PLAYERS_PER_ROOM,
            "starting_budget_quarters": room["starting_budget"],
        },
    }


async def broadcast(room_id: str) -> None:
    stale: list[WebSocket] = []
    for socket, player_id in list(connections.get(room_id, {}).items()):
        try:
            state = get_state(room_id, player_id)
            if state is not None:
                await socket.send_json({"type": "state", "state": state})
        except Exception:
            stale.append(socket)
    for socket in stale:
        connections.get(room_id, {}).pop(socket, None)


async def ensure_timer(room_id: str) -> None:
    async with _meta_lock:
        task = timer_tasks.get(room_id)
        if task is None or task.done():
            timer_tasks[room_id] = asyncio.create_task(run_auction_clock(room_id))


async def run_auction_clock(room_id: str) -> None:
    while True:
        # Fix 6: an unexpected error no longer kills the clock silently
        try:
            changed = False
            wait_seconds = 1.0
            async with room_lock(room_id):
                room = fetch_room(room_id)
                if room is None or room["status"] != "active":
                    return

                now = time.time()
                if room["result_until"] is not None:
                    remaining = room["result_until"] - now
                    if remaining <= 0:
                        order = json.loads(room["order_json"])
                        next_index = room["current_index"] + 1
                        if next_index >= len(order):
                            with connect_db() as db:
                                db.execute(
                                    "UPDATE rooms SET status='finished', current_index=?, "
                                    "current_result=NULL, result_until=NULL, deadline=NULL, "
                                    "highest_bid=0, highest_bidder=NULL WHERE room_id=?",
                                    (len(order), room_id),
                                )
                        else:
                            with connect_db() as db:
                                db.execute(
                                    "UPDATE rooms SET current_index=?, highest_bid=0, "
                                    "highest_bidder=NULL, deadline=?, current_result=NULL, "
                                    "result_until=NULL WHERE room_id=?",
                                    (next_index, now + room["timer_seconds"], room_id),
                                )
                        changed = True
                    else:
                        wait_seconds = min(1.0, remaining)
                else:
                    remaining = (room["deadline"] or now) - now
                    if remaining <= 0:
                        winner = room["highest_bidder"]
                        result: dict[str, Any]
                        order = json.loads(room["order_json"])
                        character = fetch_character(order[room["current_index"]])
                        with connect_db() as db:
                            if winner and character:
                                db.execute(
                                    "INSERT INTO room_results "
                                    "(room_id, player_id, character_id, character_name, bid, "
                                    "fame_score, power_score, created_at) "
                                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    (
                                        room_id,
                                        winner,
                                        character["id"],
                                        character["name"],
                                        room["highest_bid"],
                                        character["fame_score"],
                                        character["power_score"],
                                        now,
                                    ),
                                )
                                db.execute(
                                    "UPDATE room_players SET budget_remaining = "
                                    "budget_remaining - ? WHERE room_id = ? AND player_id = ?",
                                    (room["highest_bid"], room_id, winner),
                                )
                                winner_row = db.execute(
                                    "SELECT name FROM room_players WHERE room_id=? AND player_id=?",
                                    (room_id, winner),
                                ).fetchone()
                                result = {
                                    "type": "sold",
                                    "player_name": winner_row["name"] if winner_row else "Player",
                                    "character_name": character["name"],
                                    "bid": room["highest_bid"],
                                }
                            else:
                                result = {
                                    "type": "unsold",
                                    "character_name": character["name"] if character else "Character",
                                }
                            db.execute(
                                "UPDATE rooms SET current_result=?, result_until=?, deadline=NULL "
                                "WHERE room_id=?",
                                (json.dumps(result), now + 3, room_id),
                            )
                        changed = True
                    else:
                        wait_seconds = min(1.0, remaining)

            if changed:
                await broadcast(room_id)
            await asyncio.sleep(max(0.1, wait_seconds))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("auction clock error for room %s", room_id)
            await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    with connect_db() as db:
        db.execute("UPDATE room_players SET connected=0")
        active_rooms = [
            row["room_id"]
            for row in db.execute("SELECT room_id FROM rooms WHERE status='active'").fetchall()
        ]
    for room_id in active_rooms:
        await ensure_timer(room_id)
    yield
    tasks = list(timer_tasks.values())
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="Marvel Character Auction", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class CreateRoomRequest(BaseModel):
    host_name: str = Field(min_length=1, max_length=24)
    timer_seconds: int = Field(default=15, ge=5, le=120)
    shuffle: bool = True
    character_limit: int | None = Field(default=None, ge=1, le=200)  # Fix 4


class JoinRoomRequest(BaseModel):
    name: str = Field(min_length=1, max_length=24)  # Fix 9: no client-supplied player_id


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/room/{room_id}")
async def room_page(room_id: str) -> FileResponse:
    if fetch_room(room_id) is None:
        raise HTTPException(status_code=404, detail="Auction not found.")
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/rooms")
async def create_room(request: CreateRoomRequest) -> dict[str, str]:
    name = request.host_name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Please type your name.")
    room_id = secrets.token_hex(4).upper()
    player_id = uuid.uuid4().hex
    with connect_db() as db:
        db.execute(
            "INSERT INTO rooms (room_id, host_player_id, starting_budget, timer_seconds, "
            "shuffle, character_limit, economy_version) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                room_id,
                player_id,
                STARTING_BUDGET_QUARTERS,
                request.timer_seconds,
                int(request.shuffle),
                request.character_limit,
                ECONOMY_VERSION,
            ),
        )
        db.execute(
            "INSERT INTO room_players (room_id, player_id, name, budget_remaining, connected, joined_at) "
            "VALUES (?, ?, ?, ?, 0, ?)",
            (room_id, player_id, name, STARTING_BUDGET_QUARTERS, time.time()),
        )
    return {"room_id": room_id, "player_id": player_id, "url": f"/room/{room_id}"}


@app.post("/api/rooms/{room_id}/join")
async def join_room(room_id: str, request: JoinRoomRequest) -> dict[str, str]:
    name = request.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Please type your name.")
    player_id = uuid.uuid4().hex
    async with room_lock(room_id):
        with connect_db() as db:
            room = db.execute(
                "SELECT starting_budget FROM rooms WHERE room_id=?", (room_id,)
            ).fetchone()
            if room is None:
                raise HTTPException(status_code=404, detail="Auction not found.")
            player_count = db.execute(
                "SELECT COUNT(*) FROM room_players WHERE room_id=?", (room_id,)
            ).fetchone()[0]
            if player_count >= MAX_PLAYERS_PER_ROOM:
                raise HTTPException(
                    status_code=409,
                    detail=f"This auction is full ({MAX_PLAYERS_PER_ROOM} managers maximum).",
                )
            taken = db.execute(
                "SELECT 1 FROM room_players WHERE room_id=? AND lower(name)=lower(?)",
                (room_id, name),
            ).fetchone()
            if taken:
                raise HTTPException(status_code=409, detail="That manager name is taken.")
            db.execute(
                "INSERT INTO room_players (room_id, player_id, name, budget_remaining, "
                "connected, joined_at) VALUES (?, ?, ?, ?, 0, ?)",
                (room_id, player_id, name, room["starting_budget"], time.time()),
            )
    return {"room_id": room_id, "player_id": player_id, "name": name}


@app.get("/api/rooms/{room_id}")
async def room_state(room_id: str) -> dict[str, Any]:
    state = get_state(room_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Auction not found.")
    return state


@app.get("/api/characters")
async def list_characters() -> dict[str, Any]:
    with connect_db() as db:
        rows = db.execute("SELECT id, name FROM characters").fetchall()
    if not character_tiers:
        refresh_character_tiers()
    ordered = sorted(rows, key=lambda r: (character_tiers.get(r["id"], 3), r["name"].lower()))
    return {
        "characters": [
            {"id": r["id"], "name": r["name"], "image": f"/images/{quote(r['name'], safe='')}"}
            for r in ordered
        ]
    }


@app.get("/images/{name}")
async def character_image(name: str) -> FileResponse:
    clean_name = Path(name).name
    with connect_db() as db:
        row = db.execute("SELECT name FROM characters WHERE name=?", (clean_name,)).fetchone()
    if row:
        for stem in {clean_name, clean_name.replace(" ", "_"), clean_name.replace("_", " ")}:
            for suffix in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                image = IMAGE_DIR / f"{stem}{suffix}"
                if image.is_file():
                    return FileResponse(image)
    return FileResponse(STATIC_DIR / "no-image.svg", media_type="image/svg+xml")


async def send_error(socket: WebSocket, message: str) -> None:
    await socket.send_json({"type": "error", "message": message})


@app.websocket("/ws/{room_id}/{player_id}")
async def auction_socket(socket: WebSocket, room_id: str, player_id: str) -> None:
    room = fetch_room(room_id)
    with connect_db() as db:
        player = db.execute(
            "SELECT player_id FROM room_players WHERE room_id=? AND player_id=?",
            (room_id, player_id),
        ).fetchone()
    if room is None or player is None:
        await socket.close(code=1008)
        return

    await socket.accept()
    connections.setdefault(room_id, {})[socket] = player_id
    with connect_db() as db:
        db.execute(
            "UPDATE room_players SET connected=1 WHERE room_id=? AND player_id=?",
            (room_id, player_id),
        )
    await broadcast(room_id)

    try:
        while True:
            # Fix 7: tolerate malformed / non-object messages
            try:
                message = await socket.receive_json()
            except WebSocketDisconnect:
                raise
            except Exception:
                await send_error(socket, "Something went wrong. Please try again.")
                continue
            if not isinstance(message, dict):
                await send_error(socket, "Something went wrong. Please try again.")
                continue
            kind = message.get("type")
            async with room_lock(room_id):
                room = fetch_room(room_id)
                if room is None:
                    await send_error(socket, "This auction no longer exists.")
                    continue
                if kind == "bid":
                    if room["status"] != "active" or room["deadline"] is None:
                        await send_error(socket, "Bidding is not open right now.")
                        continue
                    if room["highest_bidder"] == player_id:
                        await send_error(socket, "You cannot outbid yourself.")
                        continue
                    with connect_db() as db:
                        pick_count = db.execute(
                            "SELECT COUNT(*) FROM room_results WHERE room_id=? AND player_id=?",
                            (room_id, player_id),
                        ).fetchone()[0]
                    if pick_count >= MAX_PICKS_ALLOWED:
                        await send_error(
                            socket,
                            f"You have reached the maximum of {MAX_PICKS_ALLOWED} characters.",
                        )
                        continue
                    bid_action = "opening" if room["highest_bid"] == 0 else "raise"
                    if message.get("action") != bid_action:
                        await send_error(socket, "Please use the bid button shown on screen.")
                        continue
                    now = time.time()
                    if room["deadline"] <= now:
                        await send_error(socket, "Bidding has closed for this character.")
                        continue
                    order = json.loads(room["order_json"])
                    if room["current_index"] >= len(order):
                        await send_error(socket, "No character is up for bidding right now.")
                        continue
                    character = fetch_character(order[room["current_index"]])
                    if character is None:  # Fix 8
                        await send_error(socket, "No character is up for bidding right now.")
                        continue
                    tier = character_tiers.get(character["id"], 3)
                    amount = (
                        TIER_BASE_PRICES_QUARTERS[tier]
                        if bid_action == "opening"
                        else room["highest_bid"] + BID_INCREMENT_QUARTERS
                    )
                    with connect_db() as db:
                        bidder = db.execute(
                            "SELECT budget_remaining FROM room_players "
                            "WHERE room_id=? AND player_id=?",
                            (room_id, player_id),
                        ).fetchone()
                    if bidder is None or amount > bidder["budget_remaining"]:
                        await send_error(socket, "You don't have enough budget for this bid.")
                        continue
                    deadline = now + room["timer_seconds"]
                    with connect_db() as db:
                        db.execute(
                            "UPDATE rooms SET highest_bid=?, highest_bidder=?, deadline=? "
                            "WHERE room_id=?",
                            (amount, player_id, deadline, room_id),
                        )
                elif kind == "host_action":
                    if player_id != room["host_player_id"]:
                        await send_error(socket, "Only the host can do that.")
                        continue
                    action = message.get("action")
                    if action == "start" and room["status"] == "lobby":
                        with connect_db() as db:
                            character_ids = [
                                row["id"] for row in db.execute("SELECT id FROM characters").fetchall()
                            ]
                        if not character_ids:
                            await send_error(socket, "No characters are available.")
                            continue
                        if room["shuffle"]:
                            random.shuffle(character_ids)
                        if room["character_limit"]:
                            character_ids = character_ids[: room["character_limit"]]
                        if not character_tiers:
                            refresh_character_tiers()
                        # Tier 1 first, then Tier 2, then Tier 3 (stable sort keeps the shuffle inside each tier)
                        character_ids.sort(key=lambda c: character_tiers.get(c, 3))
                        now = time.time()
                        with connect_db() as db:
                            db.execute("DELETE FROM room_results WHERE room_id=?", (room_id,))
                            db.execute(
                                "UPDATE room_players SET budget_remaining=? WHERE room_id=?",
                                (room["starting_budget"], room_id),
                            )
                            db.execute(
                                "UPDATE rooms SET status='active', order_json=?, current_index=0, "
                                "highest_bid=0, highest_bidder=NULL, deadline=?, paused_remaining=NULL, "
                                "current_result=NULL, result_until=NULL WHERE room_id=?",
                                (json.dumps(character_ids), now + room["timer_seconds"], room_id),
                            )
                        await ensure_timer(room_id)
                    elif action == "pause" and room["status"] == "active":
                        remaining = max(0, math.ceil((room["deadline"] or time.time()) - time.time()))
                        with connect_db() as db:
                            db.execute(
                                "UPDATE rooms SET status='paused', paused_remaining=?, deadline=NULL "
                                "WHERE room_id=?",
                                (remaining, room_id),
                            )
                    elif action == "resume" and room["status"] == "paused":
                        with connect_db() as db:
                            db.execute(
                                "UPDATE rooms SET status='active', deadline=?, "
                                "paused_remaining=NULL WHERE room_id=?",
                                (time.time() + max(1, room["paused_remaining"] or 1), room_id),
                            )
                        await ensure_timer(room_id)
                    elif action == "skip" and room["status"] == "active":
                        order = json.loads(room["order_json"])
                        character = (
                            fetch_character(order[room["current_index"]])
                            if room["current_index"] < len(order) else None
                        )
                        now = time.time()
                        result = {
                            "type": "skipped",
                            "character_name": character["name"] if character else "Character",
                        }
                        with connect_db() as db:
                            db.execute(
                                "UPDATE rooms SET current_result=?, result_until=?, "
                                "deadline=NULL, highest_bid=0, highest_bidder=NULL "
                                "WHERE room_id=?",
                                (json.dumps(result), now + 3, room_id),
                            )
                    elif action == "reset":
                        with connect_db() as db:
                            db.execute("DELETE FROM room_results WHERE room_id=?", (room_id,))
                            db.execute(
                                "UPDATE room_players SET budget_remaining=? WHERE room_id=?",
                                (room["starting_budget"], room_id),
                            )
                            db.execute(
                                "UPDATE rooms SET status='lobby', order_json='[]', current_index=0, "
                                "highest_bid=0, highest_bidder=NULL, deadline=NULL, paused_remaining=NULL, "
                                "result_until=NULL, current_result=NULL WHERE room_id=?",
                                (room_id,),
                            )
                    elif action == "set_timer":
                        new_seconds = message.get("timer_seconds")
                        if (
                            not isinstance(new_seconds, int)
                            or isinstance(new_seconds, bool)
                            or not (5 <= new_seconds <= 120)
                        ):
                            await send_error(socket, "Bid time must be between 5 and 120 seconds.")
                            continue
                        with connect_db() as db:
                            db.execute(
                                "UPDATE rooms SET timer_seconds=? WHERE room_id=?",
                                (new_seconds, room_id),
                            )
                            if room["status"] == "active" and room["deadline"] is not None:
                                db.execute(
                                    "UPDATE rooms SET deadline=? WHERE room_id=?",
                                    (time.time() + new_seconds, room_id),
                                )
                            elif room["status"] == "paused":
                                db.execute(
                                    "UPDATE rooms SET paused_remaining=? WHERE room_id=?",
                                    (new_seconds, room_id),
                                )
                    elif action == "end_auction":
                        with connect_db() as db:
                            db.execute(
                                "UPDATE rooms SET status='finished', current_result=NULL, "
                                "result_until=NULL, deadline=NULL, highest_bid=0, "
                                "highest_bidder=NULL WHERE room_id=?",
                                (room_id,),
                            )
                    else:
                        await send_error(socket, "You can't do that right now.")
                        continue
                else:
                    await send_error(socket, "Something went wrong. Please try again.")
                    continue
            await broadcast(room_id)
    except WebSocketDisconnect:
        pass
    finally:
        room_connections = connections.get(room_id, {})
        room_connections.pop(socket, None)
        if player_id not in room_connections.values():
            with connect_db() as db:
                db.execute(
                    "UPDATE room_players SET connected=0 WHERE room_id=? AND player_id=?",
                    (room_id, player_id),
                )
        await broadcast(room_id)
