import mimetypes
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

CHARACTERS = {
    # 1–50
    "Spider-Man": "https://upload.wikimedia.org/wikipedia/en/2/21/Web_of_Spider-Man_Vol_1_129-1.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Iron_Man": "https://upload.wikimedia.org/wikipedia/en/4/47/Iron_Man_%28circa_2018%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Captain_America": "https://cdn.britannica.com/30/182830-050-96F2ED76/Chris-Evans-title-character-Joe-Johnston-Captain.jpg",
    "Thor": "https://cdn.britannica.com/73/182873-050-E1C686F4/Chris-Hemsworth-Thor-Thor-The-Dark-World.jpg",
    "Hulk": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/2/29/Hulk_Infobox.jpg/revision/latest?cb=20260925124237",
    "Black_Widow": "https://upload.wikimedia.org/wikipedia/en/e/e9/Black_Widow_%282021_film%29_poster.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Hawkeye": "https://static.wikia.nocookie.net/characters-in-fiction/images/4/4d/Clint_barton_hawkeye_Render.png/revision/latest?cb=20190809081329",
    "Doctor_Strange": "https://upload.wikimedia.org/wikipedia/en/1/18/Benedict_Cumberbatch_as_Doctor_Strange.jpeg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Black_Panther": "https://cdn.britannica.com/26/182826-050-0FEF618D/publicity-poster-Black-Panther-character-Tchalla-Black-Ryan-2017.jpg",
    "Captain_Marvel": "https://upload.wikimedia.org/wikipedia/en/f/f0/Captain_Marvel_%28Mar-Vell%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Ant-Man": "https://upload.wikimedia.org/wikipedia/en/6/6b/Irredeemable_Ant-Man_Vol_1_5_Textless.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Wasp": "https://upload.wikimedia.org/wikipedia/en/6/6e/Evangeline_Lilly_as_Wasp.jpeg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Falcon": "https://upload.wikimedia.org/wikipedia/en/9/9e/Falcon_%28Samuel_Thomas_%22Sam%22_Wilson%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Winter_Soldier": "https://i.redd.it/txxd4velfkg91.jpg",
    "Scarlet_Witch": "https://static.wikia.nocookie.net/marvelmovies/images/2/21/DSMOM_-_Scarlet_Witch.jpg/revision/latest/scale-to-width-down/1200?cb=20220410131401",
    "Vision": "https://cdn.marvel.com/content/2x/013vis_ons_cut_mob_01_1.webp",
    "War_Machine": "https://upload.wikimedia.org/wikipedia/en/e/e6/War_Machine_%28James_Rhodes%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Shang-Chi": "https://upload.wikimedia.org/wikipedia/en/6/62/Shang-Chi_Vol_1_%2C1.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Daredevil": "https://upload.wikimedia.org/wikipedia/en/1/1b/Charlie_Cox_Daredevil.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Moon_Knight": "https://upload.wikimedia.org/wikipedia/en/4/4a/Moon_Knight_%28Marc_Spector%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Wolverine": "https://upload.wikimedia.org/wikipedia/commons/d/d5/Hugh_Jackman_as_Wolverine.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Deadpool": "https://upload.wikimedia.org/wikipedia/en/2/23/Deadpool_%282016_poster%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Professor_X": "https://upload.wikimedia.org/wikipedia/en/9/9e/Charles_Xavier_%28Patrick_Stewart%29.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Magneto": "https://upload.wikimedia.org/wikipedia/en/e/e9/Magneto_%28Marvel_Comics_character%29.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Jean_Grey": "https://i.redd.it/genso57qng9g1.jpeg",
    "Cyclops": "https://upload.wikimedia.org/wikipedia/en/e/e9/Cyclops_%28Scott_Summers_circa_2019%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Storm": "https://static.wikia.nocookie.net/x-men/images/4/40/Fearless_Storm.jpg/revision/latest?cb=20220626061204",
    "Mystique": "https://upload.wikimedia.org/wikipedia/en/6/68/Mystique_%28circa_2020%29.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Beast": "https://upload.wikimedia.org/wikipedia/en/0/0b/Beast_%28Hank_McCoy_-_circa_2019%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Nightcrawler": "https://upload.wikimedia.org/wikipedia/en/f/f7/Nightcrawler_%28character%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Mr_Fantastic": "https://static.wikia.nocookie.net/p__/images/5/58/Mr.Fantasic.jpg/revision/latest?cb=20260209205233&path-prefix=protagonist",
    "Invisible_Woman": "https://upload.wikimedia.org/wikipedia/en/a/aa/MarvelRivals-SueStorm.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Human_Torch": "https://cms-media.veve.me/uploads/2026/02/688c55674b2865f19f5b1dc6_AD_4nXfS7W0gtpgL8n90y_at7EACkG9z20W_dgiIvi1ZaTvbMYhQDgbGNSA7xNPkhnsLUPpL1mhtgSWcLb3R8b07AkrvHwCviSYwpgQv9xSyQKeUAzWwfVZDODDbvTaxdx2_DDMsbyVu_WeH1z2KJmLJph8.jpeg",
    "The_Thing": "https://preview.redd.it/whose-the-strongest-marvel-character-the-thing-could-defeat-v0-nd1r28qqih6c1.jpeg?auto=webp&s=0a2b08f6da833906e6ac764fed9249b768bf6d96",
    "Silver_Surfer": "https://static.wikia.nocookie.net/superheroes/images/9/92/Silver_Surfer.jpg/revision/latest?cb=20240321184311",
    "Galactus": "https://upload.wikimedia.org/wikipedia/en/a/a7/Galactus_%282018%29.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Nova": "https://upload.wikimedia.org/wikipedia/en/7/72/Nova_%28Sam_Alexander%29.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Adam_Warlock": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/0/08/Adam_Warlock_Infobox.png/revision/latest?cb=20230823213057",
    "Star-Lord": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/6/6c/Star-Lord_Infobox.jpg/revision/latest?cb=20241126002144",
    "Rocket_Raccoon": "https://upload.wikimedia.org/wikipedia/en/f/fc/Rocket_Raccoon_singing_in_a_spaceship%2C_from_Guardians_of_the_Galaxy_Vol_3%2C_2023.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Thanos": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/2/27/Thanos_Infobox.png/revision/latest?cb=20250119155740",
    "Loki": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/b/b5/Loki_Infobox.png/revision/latest?cb=20250203204518",
    "Doctor_Doom": "https://upload.wikimedia.org/wikipedia/en/e/e1/Doctor_Doom_%28circa_2019%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=thumbnail_unscaled",
    "Green_Goblin": "https://upload.wikimedia.org/wikipedia/en/3/35/Green_Goblin_Comic_Art_by_Miguel_Mercado.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Venom": "https://i.redd.it/oln7sf5yj5mc1.jpeg",
    "Carnage": "https://upload.wikimedia.org/wikipedia/en/8/87/Carnage_%28Marvel_Comics_character%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Ultron": "https://upload.wikimedia.org/wikipedia/en/7/74/Ultron_%28Marvel_Comics_character%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Kang_the_Conqueror": "https://static.wikia.nocookie.net/marveldatabase/images/5/5f/Timeless_Vol_1_1_Textless.jpg/revision/latest?cb=20211209001859",
    "Red_Skull": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/6/6d/Red_Skull_Infobox.png/revision/latest?cb=20190808103105",
    "Kingpin": "https://upload.wikimedia.org/wikipedia/en/c/cf/Vincent_D%27Onofrio_as_Wilson_Fisk_in_Daredevil_%28TV_series%29.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",

    # 51–100
    "Groot": "https://static.wikia.nocookie.net/marvelmovies/images/4/4c/GOTG_Groot_Poster.jpg/revision/latest?cb=20160512212218",
    "Drax": "https://upload.wikimedia.org/wikipedia/en/0/02/Drax-cover.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Gamora": "https://upload.wikimedia.org/wikipedia/en/5/54/Zoe_Saldana_as_Gamora.jpeg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Nebula": "https://upload.wikimedia.org/wikipedia/en/0/0c/Karen_Gillan_as_Nebula.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Mantis": "https://cdn.marvel.com/content/2x/045mts_ons_cut_mob_01_2.webp",
    "Yondu": "https://i.redd.it/hfamhxxhyuq21.png",
    "Nick_Fury": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/a/a3/Nick_Fury_Infobox.png/revision/latest/scale-to-width-down/1200?cb=20240802141551",
    "Maria_Hill": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/f/f4/Maria_Hill_Infobox.jpg/revision/latest?cb=20250203210426",
    "Phil_Coulson": "https://thumb.wikimedia.org/wikipedia/en/thumb/5/51/Phil_Coulson_%28Earth-616%29.jpg/250px-Phil_Coulson_%28Earth-616%29.jpg?utm_source=en.wikipedia.org&utm_campaign=parser&utm_content=thumbnail",
    "Peggy_Carter": "https://static.wikia.nocookie.net/heroes-and-villain/images/8/88/Peggy_Carter.jpg/revision/latest?cb=20250731180854",
    "Valkyrie": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/d/d8/Valkyrie_in_LoveAndThunder_Poster.png/revision/latest?cb=20231021012751",
    "Heimdall": "https://i.redd.it/vg4m7nt6gvf11.jpg",
    "Odin": "https://upload.wikimedia.org/wikipedia/en/5/5d/Odin_%28Marvel_Comics_character%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Hela": "https://upload.wikimedia.org/wikipedia/en/d/db/Hela.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Sif": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/a/a6/Lady_Sif_L%26T.png/revision/latest?cb=20220908184504",
    "Wong": "https://upload.wikimedia.org/wikipedia/en/0/01/Marvel%27s_Wong_%282022%29.webp?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Ancient_One": "https://upload.wikimedia.org/wikipedia/en/5/56/The_Ancient_One_by_artist_Carl_Potts.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Mordo": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/9/98/Karl_Mordo.png/revision/latest?cb=20231020202643",
    "Dormammu": "https://static.wikia.nocookie.net/characterprofile/images/9/96/Dormammu-2.png/revision/latest?cb=20170305195225",
    "Shuri": "https://upload.wikimedia.org/wikipedia/en/5/5b/Letitia_Wright_as_Shuri_in_Black_Panther_Wakanda_Forever_poster.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Okoye": "https://preview.redd.it/yes-or-no-for-the-avengers-okoye-v0-9roiagyrtypd1.jpeg?auto=webp&s=b5bfa1cb80848b816be249ff91c1dbf48c3b4a52",
    "M_Baku": "https://upload.wikimedia.org/wikipedia/en/6/63/Manape.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Killmonger": "https://upload.wikimedia.org/wikipedia/en/e/e6/Black_Panther_Vol4_37.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Namor": "https://cdn.marvel.com/content/2x/namor1.webp",
    "Ms_Marvel": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/2/22/Ms._Marvel_Infobox.png/revision/latest/scale-to-width-down/1200?cb=20240120054811",
    "She-Hulk": "https://i.redd.it/5isr16f69pte1.jpeg",
    "Kate_Bishop": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/d/d9/Kate_Bishop_Infobox.jpg/revision/latest?cb=20240222150059",
    "Yelena_Belova": "https://upload.wikimedia.org/wikipedia/en/e/e2/Comic_Still_of_Yelena_Belova_as_the_Super-Adaptoid.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Red_Guardian": "https://static.wikia.nocookie.net/disney/images/5/55/Red_Guardian_-_Profile.png/revision/latest?cb=20250422221533",
    "Taskmaster": "https://upload.wikimedia.org/wikipedia/en/7/7c/Cover_of_Avengers-196.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Ghost_Rider": "https://upload.wikimedia.org/wikipedia/en/f/f8/Ghost_Rider_%28Robbie_Reyes%29.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Blade": "https://upload.wikimedia.org/wikipedia/en/e/e0/Wesley_Snipes_as_Blade.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Punisher": "https://static.wikia.nocookie.net/marvelcinematicuniverse/images/1/1c/Punisher_Infobox.png/revision/latest?cb=20261109132156",
    "Luke_Cage": "https://www.syfy.com/sites/syfy/files/styles/scale_1280/public/2020/02/lukecagehero.jpg",
    "Iron_Fist": "https://upload.wikimedia.org/wikipedia/en/0/00/Iron_Fist_%28Danny_Rand%29.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Jessica_Jones": "https://static.time.com/v3/assets/bltea6093859af6183b/blt14586942e8081300/698871f70a4a22c72d9c7249/jessica-jones-marvel.jpg?branch=production",
    "Elektra": "https://upload.wikimedia.org/wikipedia/en/a/af/Elektra_3.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Bullseye": "https://static.wikia.nocookie.net/pure-evil-wiki/images/c/ce/Bullseye_Greatest_Hits_Vol_1_5_Textless.jpg/revision/latest?cb=20220303101324",
    "Rogue": "https://upload.wikimedia.org/wikipedia/en/e/e4/Anna_Paquin_Rogue.webp?utm_source=en.wikipedia.org&utm_campaign=parser&utm_content=thumbnail_unscaled",
    "Gambit": "https://cdn.marvel.com/content/2x/356gmb_com_mas_mob_01_1.webp",
    "Colossus": "https://i.redd.it/c3in7ozit2gd1.jpg",
    "Iceman": "https://upload.wikimedia.org/wikipedia/en/0/03/Iceman.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Angel": "https://i.redd.it/q1mhkaewq85h1.png",
    "Kitty_Pryde": "https://static.wikia.nocookie.net/marveldatabase/images/1/16/Exceptional_X-Men_Vol_1_10_Pride_Variant_Textless.jpg/revision/latest/scale-to-width-down/1200?cb=20250523091103",
    "Psylocke": "https://upload.wikimedia.org/wikipedia/en/7/73/Excalibur_%28Vol._4%29%2C_No._19_%28Textless_Variant%29.jpg?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Cable": "https://cdn.marvel.com/content/2x/056cbl_com_inl_01.webp",
    "Domino": "https://upload.wikimedia.org/wikipedia/en/4/46/Domino_%28Neena_Thurman%29.png?utm_source=en.wikipedia.org&utm_campaign=index&utm_content=original",
    "Sabretooth": "https://preview.redd.it/whats-is-everyones-thoughts-on-sabretooth-as-a-character-v0-i8n8n2vfzkkh1.jpg?width=636&format=pjpg&auto=webp&s=b9bd32c53d207fd241823f518e8b36f40490e7a2",
    "Juggernaut": "https://i.redd.it/w5do0wculk7b1.png",
    "Apocalypse": "https://static.wikia.nocookie.net/xmenmovies/images/a/ab/ApocalypseFP.jpg/revision/latest?cb=20160422202430",
}

OUT_DIR = Path("marvel_characters")
OUT_DIR.mkdir(exist_ok=True)
HEADERS = {"User-Agent": "MarvelCharacterCollector/1.0 (https://localhost; personal-use)"}
REQUEST_DELAY = 1.5
MAX_RETRIES = 4


def get_extension(content_type: str | None, url: str) -> str:
    if content_type:
        mime = content_type.split(";")[0].strip().lower()
        ext = mimetypes.guess_extension(mime)
        if ext == ".jpe":
            return ".jpg"
        if ext:
            return ext
    suffix = Path(urlparse(url).path).suffix
    return suffix if suffix else ".jpg"


def download_with_retry(name: str, url: str) -> Path | None:
    existing = list(OUT_DIR.glob(f"{name}.*"))
    if existing:
        print(f"Skipped (already exists): {existing[0]}")
        return existing[0]

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=25) as resp:
                ext = get_extension(resp.headers.get("Content-Type"), url)
                out_path = OUT_DIR / f"{name}{ext}"
                out_path.write_bytes(resp.read())
                print(f"Downloaded: {out_path}")
                return out_path
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < MAX_RETRIES:
                retry_after = e.headers.get("Retry-After")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt
                print(f"Rate limited on {name} (429). Waiting {wait:.1f}s (attempt {attempt}/{MAX_RETRIES})...")
                time.sleep(wait)
                continue
            print(f"Failed {name}: {e}")
            return None
        except Exception as e:
            print(f"Failed {name}: {e}")
            return None
    return None


def main() -> None:
    downloaded_files: list[Path] = []
    for name, url in CHARACTERS.items():
        file_path = download_with_retry(name, url)
        if file_path:
            downloaded_files.append(file_path)
        time.sleep(REQUEST_DELAY)

    with zipfile.ZipFile("marvel_characters.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in downloaded_files:
            zf.write(file_path, arcname=file_path.name)

    print(f"\nDone! {len(downloaded_files)}/{len(CHARACTERS)} images saved to marvel_characters.zip")


if __name__ == "__main__":
    main()
