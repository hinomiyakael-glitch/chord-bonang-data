import errno
import hashlib
import json
import os
import re
import shutil
import time
import unicodedata
import urllib.request
from contextlib import contextmanager
from urllib.parse import quote, unquote
from flask import Flask, jsonify, render_template, request, send_from_directory

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SONGS_DIR = os.path.join(BASE_DIR, "songs")
DATA_DIR = os.path.join(BASE_DIR, "data")

PLAYLISTS_FILE = os.path.join(DATA_DIR, "playlists.json")
SEARCH_REQUESTS_FILE = os.path.join(DATA_DIR, "search_requests.json")
PLAY_COUNTS_FILE = os.path.join(DATA_DIR, "play_counts.json")
ARTIST_CACHE_FILE = os.path.join(DATA_DIR, "artist_popular_cache.json")
CATALOG_FILE = os.path.join(DATA_DIR, "artist_catalog.json")

PLAYLISTS_LOCK_FILE = os.path.join(DATA_DIR, ".playlists.lock")
SEARCH_REQUESTS_LOCK_FILE = os.path.join(DATA_DIR, ".search_requests.lock")
PLAY_COUNTS_LOCK_FILE = os.path.join(DATA_DIR, ".play_counts.lock")
ARTIST_CACHE_LOCK_FILE = os.path.join(DATA_DIR, ".artist_cache.lock")
CATALOG_LOCK_FILE = os.path.join(DATA_DIR, ".artist_catalog.lock")

CATALOG_VERSION = 1
ARTIST_CACHE_TTL_SECONDS = 30 * 24 * 60 * 60
ARTIST_NEGATIVE_TTL_SECONDS = 6 * 60 * 60
MAX_RELATED_LOCAL = 8
MAX_RELATED_POPULAR_PER_ARTIST = 6
MAX_RELATED_TOTAL = 15

GEMINI_MODEL = "gemini-flash-latest"
GEMINI_API_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"

os.makedirs(SONGS_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

app = Flask(__name__)

POPULAR_SONGS_BY_ARTIST = {
    "seventeen": [
        "Selalu Mengalah",
        "Hal Terindah",
        "Jaga Slalu Hatimu",
        "Menemukanmu",
        "Kemarin",
        "Ayah",
        "Renungan Jiwa",
        "Cinta Tak Berujung",
        "Bukan Aku",
        "Mimpi Yang Hilang",
    ],
    "sheila on 7": [
        "Seberapa Pantas",
        "Melompat Lebih Tinggi",
        "Hari Bersamanya",
        "Film Favorit",
        "Dan",
        "Sephia",
        "Lapang Dada",
        "Kita",
        "Anugerah Terindah Yang Pernah Kumiliki",
        "Pemuja Rahasia",
    ],
    "peterpan": [
        "Bintang di Surga",
        "Mungkin Nanti",
        "Semua Tentang Kita",
        "Menghapus Jejakmu",
        "Ada Apa Denganmu",
        "Topeng",
        "Kukatakan Dengan Indah",
        "Khayalan Tingkat Tinggi",
        "Yang Terdalam",
        "Sahabat",
    ],
    "dewa 19": [
        "Kangen",
        "Pupus",
        "Separuh Nafas",
        "Roman Picisan",
        "Cinta 'Kan Membawamu Kembali",
        "Arjuna",
        "Risalah Hati",
        "Sedang Ingin Bercinta",
        "Kamulah Satu-Satunya",
        "Hadapi Dengan Senyuman",
    ],
    "ungu": [
        "Demi Waktu",
        "Cinta Dalam Hati",
        "Kekasih Gelapku",
        "Laguku",
        "Tercipta Untukku",
        "Andai Aku Bisa",
        "Hampa Hatiku",
        "Seperti Yang Dulu",
        "Ciuman Pertama",
        "Bayang Semu",
    ],
    "kerispatih": [
        "Mengenangmu",
        "Tapi Bukan Aku",
        "Demi Cinta",
        "Tak Lekang oleh Waktu",
        "Kejujuran Hati",
        "Bila Rasaku Ini Rasamu",
        "Lupakan Aku",
        "Cinta Putih",
        "Aku Harus Jujur",
        "Tertatih",
    ],
    "afgan": [
        "Sadis",
        "Bukan Cinta Biasa",
        "Terima Kasih Cinta",
        "Panah Asmara",
        "Jodoh Pasti Bertemu",
        "Ku Dengannya Kau Dengan Dia",
        "Wajah Pesona",
        "Knock Me Out",
        "Dia Dia Dia",
        "Kunci Hati",
    ],
    "budi doremi": [
        "Tolong",
        "Melukis Senja",
        "Doremi",
        "Friendzone",
        "Mesin Waktu",
        "Tak Kan Hilang",
        "Asalkan Kau Bahagia",
        "Maafkan Aku",
        "Lampu Kuning",
        "Ku Ingin Kau Tahu",
    ],
    "tulus": [
        "Hati-Hati di Jalan",
        "Teh hijau",
        "Monokrom",
        "Ruang Sendiri",
        "Jangan Cintai Aku Apa Adanya",
        "Tujuh Belas",
        "Jatuh Suka",
        "Pamit",
        "Sepatu",
        "Teman Hidup",
        "Manusia Kuat",
        
    ],
    "juicy luicy": [
        "Lantas",
        "Sialan",
        "Tampar",
        "Mawar Jingga",
        "Bukan Orangnya",
        "Tanggung Jawab",
        "Tanpa Tergesa",
        "Terlalu Tinggi",
        "Aku Wanita Biasa",
        "Sajadah Panjang",
    ],
    "for revenge": [
        "Serana",
        "Jakarta Hari Ini",
        "Pulang",
        "Penyangkalan",
        "Sadness and Sorrow",
        "Jeda",
        "Demi Kamu",
        "Sendiri",
        "Kau Yang Sempurna",
        "Bukan Dia",
    ],
    "hindia": [
        "Rumah ke Rumah",
        "Evaluasi",
        "Secukupnya",
        "Membasuh",
        "Cincin",
        "Everything u are",
        "Kita ke Sana",
        "Apapun Yang Terjadi",
        "Besok Mungkin Kita Sampai",
        "Janji Palsu",
    ],
    "nadin amizah": [
        "Bertaut",
        "Sorai",
        "Amin Paling Serius",
        "Rayuan Perempuan Gila",
        "Semua Aku Dirayakan",
        "Taruh",
        "Seperti Tulang",
        "Beranjak Dewasa",
        "Mendarah",
        "Cermin",
    ],
    "pamungkas": [
        "To the Bone",
        "Monolog",
        "Kenangan Manis",
        "One Only",
        "Closure",
        "Sorry",
        "I Love You but I'm Letting Go",
        "Putri Wulan",
        "Bambung",
        "Birdy",
    ],
    "last child": [
        "Duka",
        "Seluruh Nafas Ini",
        "Pedih",
        "Tak Pernah Ternilai",
        "Sekuat Hatimu",
        "Diary Depresiku",
        "Percayalah",
        "Bernafas Tanpamu",
        "Penghianatan",
        "Dendang Anak Nelayan",
    ],
    "bernadya": [
        "Satu Bulan",
        "Kata Mereka Ini Berlebihan",
        "Untungnya, Hidup Harus Tetap Berjalan",
        "Lama-Lama",
        "Masa Sepi",
        "Sialnya, Hidup Harus Tetap Berjalan",
        "Percaya Aku",
        "Kini Mereka Tahu",
        "Ambisius",
        "Terlintas",
    ],
    "judika": [
        "Aku Yang Tersakiti",
        "Bukan Dia Tapi Aku",
        "Mama Papa Larang",
        "Cinta Karena Cinta",
        "Bagaimana Kalau Aku Tidak Baik-Baik Saja",
        "Putus atau Terus",
        "Jikalau Kau Cinta",
        "Setengah Mati Merindu",
        "Sampai Kau Jadi Milikku",
        "Hingga Akhir Waktu",
    ],
    "cakra khan": [
        "Kekasih Bayangan",
        "Harus Terpisah",
        "Setelah Kau Tiada",
        "Mencari Hati Yang Hilang",
        "Kepastian",
        "Adalah Aku",
        "Salah Tapi Baik",
        "Kamu Adalah",
        "Luka yang Kurindu",
        "Terlanjur Cinta",
    ],
    "irwansyah": [
        "Pecinta Wanita",
        "Perempuanku",
        {"title": "My Heart", "artists": ["Acha Septriasa", "Irwansyah"]},
        "Camelia",
        "Bintang Hatiku",
        "Aku Bukan Pilihan",
        "Kangen",
        "Kuingin Selamanya",
        "Cinta Di Ujung Jalan",
        "Pencari Cinta Sejati",
        "Hanya Kamu",
    ],
    "acha septriasa": [
        {"title": "My Heart", "artists": ["Acha Septriasa", "Irwansyah"]},
    ],
    "guyonwaton": [
        "Patah Hati",
        "Kowe Lan Kenangan",
        "Korban Janji",
        "Perlahan",
        "Pingal",
        "Widodari",
        "Sanes",
        "Nemen",
        "Klebus",
        "Lungamu Ninggal Kenangan",
    ],
    "denny caknan": [
        "Kartonyono Medot Janji",
        "Sugeng Dalu",
        "Los Dol",
        "Widodari",
        "Satru",
        "Klebus",
        "Cundamani",
        "Kalih Welasku",
        "Nemen",
        "Negoro Angin",
    ],
    "padi": [
        "Kasih Tak Sampai",
        "Sobat",
        "Mahadewi",
        "Begitu Indah",
        "Semua Tak Sama",
        "Harmoni",
        "Menanti Sebuah Jawaban",
        "Ternyata Cinta",
        "Sang Penghibur",
        "Hitam",
    ],
    "st 12": [
        "Putri Iklan",
        "P.U.S.P.A",
        "Jangan Pernah Berubah",
        "Saat Terakhir",
        "Aku Masih Sayang",
        "Rasa Yang Tertinggal",
        "Cari Pacar Lagi",
        "Kebesaranmu",
        "Isabella",
        "Biarkan Jatuh Cinta",
    ],
    "govinda": [
        "Hal Hebat",
        "Bawa Aku Lari",
        "Siapa Yang Pantas",
        "Tersimpan Hati",
        "Mau Kamu",
        "Rahasia Hati",
        "Arah Yang Benar",
        "Ikhlas",
        "Lupakan Saja",
        "Cinta Yang Sempurna",
    ],
    "adrian khalif": [
        "Made in Jakarta",
        "Jiwa yang Bersedih",
        "2001x",
        "Soflight",
        "Warm Up",
        "Sialan",
        "Tak Ada Ujungnya",
        "Mimpi",
        "Senja",
        "Terang",
    ],
    "keisya levronka": [
        "Tak Ingin Usai",
        "Tak Pantas Terluka",
        "Mengejar Matahari",
        "Lagu Untuk Hari Ini",
        "Nikmati Saja",
        "Jadi Kekasihku Saja",
        "Tergesa",
        "Damai",
        "Satu-Satu",
        "Cerita Kita",
    ],
    "green day": [
        "Boulevard of Broken Dreams",
        "Basket Case",
        "Wake Me Up When September Ends",
        "21 Guns",
        "American Idiot",
        "Good Riddance (Time of Your Life)",
        "When I Come Around",
        "Holiday",
        "She",
        "Minority",
    ],
    "oasis": [
        "Wonderwall",
        "Don't Look Back in Anger",
        "Champagne Supernova",
        "Stop Crying Your Heart Out",
        "Stand by Me",
        "Live Forever",
        "Supersonic",
        "Slide Away",
        "Morning Glory",
        "Some Might Say",
    ],
    "george benson": [
        "Nothing's Gonna Change My Love for You",
        "The Greatest Love of All",
        "Give Me the Night",
        "On Broadway",
        "In Your Eyes",
        "Turn Your Love Around",
        "Never Give Up on a Good Thing",
        "Breezin'",
        "Love x Love",
        "Kisses in the Moonlight",
    ],
    "threesixty": [
        "Sampai Nanti",
        "Dewi",
        "Bertahan",
        "Melangkah",
        "Terbang",
        "Sendiri",
        "Rindu",
        "Kembali",
        "Jauh",
        "Temani",
    ],
    "paul aro": [
        "Biar Kita Jadi Kenangan",
        "Menunggu Kamu",
        "Sisa Rasa",
        "Tetap Di Sini",
        "Tanpa Batas",
        "Hilang",
        "Satu Hati",
        "Bertahan",
        "Luka Lama",
        "Kisah Kita",
    ],
    "zivilia": [
        "Aisiteru 1",
        "Aisiteru 2",
        "Aisiteru 3",
    ],
    "ifan seventeen": [
        "Jangan Paksa Rindu",
    ]
}

ARTIST_DISPLAY_NAMES = {
    "seventeen": "Seventeen",
    "sheila on 7": "Sheila on 7",
    "peterpan": "Peterpan",
    "dewa 19": "Dewa 19",
    "ungu": "Ungu",
    "kerispatih": "Kerispatih",
    "afgan": "Afgan",
    "budi doremi": "Budi Doremi",
    "tulus": "Tulus",
    "juicy luicy": "Juicy Luicy",
    "for revenge": "For Revenge",
    "hindia": "Hindia",
    "nadin amizah": "Nadin Amizah",
    "pamungkas": "Pamungkas",
    "last child": "Last Child",
    "bernadya": "Bernadya",
    "judika": "Judika",
    "cakra khan": "Cakra Khan",
    "irwansyah": "Irwansyah",
    "acha septriasa": "Acha Septriasa",
    "guyonwaton": "GuyonWaton",
    "denny caknan": "Denny Caknan",
    "padi": "Padi",
    "st 12": "ST 12",
    "govinda": "Govinda",
    "adrian khalif": "Adrian Khalif",
    "keisya levronka": "Keisya Levronka",
    "green day": "Green Day",
    "oasis": "Oasis",
    "george benson": "George Benson",
    "threesixty": "Threesixty",
    "paul aro": "Paul Aro",
    "zivilia": "Zivilia",
    "ifan seventeen": "Ifan Seventeen",
}

ARTIST_SPLIT_PATTERN = re.compile(
    r"\s*(?:&|,|\bfeat\b\.?|\bft\b\.?|\bx\b)\s*",
    re.IGNORECASE,
)


def split_artists(artist_string):
    raw = (artist_string or "").strip()
    if not raw:
        return []
    parts = ARTIST_SPLIT_PATTERN.split(raw)
    names = []
    seen = set()
    for p in parts:
        name = p.strip(" -")
        if not name:
            continue
        key = name.lower()
        if key not in seen:
            seen.add(key)
            names.append(name)
    return names or [raw]


def load_json_file(path, default):
    if not os.path.exists(path) or os.path.isdir(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json_file(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.isdir(path):
        shutil.rmtree(path)
    tmp_path = f"{path}.tmp"
    serialized = json.dumps(data, ensure_ascii=False, indent=2)
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(serialized)
    try:
        os.replace(tmp_path, path)
    except OSError as e:
        if e.errno in (errno.EBUSY, errno.EXDEV, errno.EINVAL):
            with open(path, "w", encoding="utf-8") as f:
                f.write(serialized)
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
        else:
            raise


def normalize_artist_key(name):
    return re.sub(r"\s+", " ", (name or "").strip()).lower()


def slugify(text):
    value = unicodedata.normalize("NFKD", (text or "").strip().lower())
    value = value.encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or "song"


def display_name_for_key(key):
    normalized = normalize_artist_key(key)
    if normalized in ARTIST_DISPLAY_NAMES:
        return ARTIST_DISPLAY_NAMES[normalized]
    raw = (key or "").strip()
    if not raw:
        return normalized
    if raw == raw.lower():
        return raw.title()
    return raw


def make_song_id(title, artist_keys, explicit_id=None):
    if explicit_id:
        return str(explicit_id).strip().lower()
    keys = sorted({normalize_artist_key(k) for k in artist_keys if normalize_artist_key(k)})
    primary = keys[0] if keys else "artist"
    return f"{slugify(primary)}--{slugify(title)}"


@contextmanager
def file_lock(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+", encoding="utf-8") as lock_handle:
        if fcntl is not None:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)


def compute_seed_hash():
    serialized = json.dumps(POPULAR_SONGS_BY_ARTIST, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(serialized.encode("utf-8")).hexdigest()


def empty_catalog():
    return {
        "_meta": {"version": CATALOG_VERSION, "updated_at": 0, "seed_hash": ""},
        "artists": {},
        "songs": {},
    }


def normalize_catalog(data):
    if not isinstance(data, dict):
        return empty_catalog()

    if isinstance(data.get("artists"), dict) and isinstance(data.get("songs"), dict):
        catalog = {
            "_meta": data.get("_meta") if isinstance(data.get("_meta"), dict) else {},
            "artists": {},
            "songs": {},
        }
        for key, artist in data["artists"].items():
            if not isinstance(artist, dict):
                continue
            normalized_key = normalize_artist_key(key)
            if not normalized_key:
                continue
            songs = artist.get("songs")
            catalog["artists"][normalized_key] = {
                "display_name": (artist.get("display_name") or display_name_for_key(key)).strip(),
                "aliases": [
                    str(a).strip()
                    for a in artist.get("aliases", [])
                    if str(a).strip()
                ] if isinstance(artist.get("aliases"), list) else [],
                "songs": [
                    str(s).strip().lower()
                    for s in songs
                    if str(s).strip()
                ] if isinstance(songs, list) else [],
            }
        for song_id, song in data["songs"].items():
            if not isinstance(song, dict):
                continue
            normalized_id = str(song_id or "").strip().lower()
            title = str(song.get("title") or "").strip()
            if not normalized_id or not title:
                continue
            artists = song.get("artists") if isinstance(song.get("artists"), list) else []
            normalized_artists = []
            for name in artists:
                key = normalize_artist_key(str(name))
                if key and key not in normalized_artists:
                    normalized_artists.append(key)
            catalog["songs"][normalized_id] = {
                "title": title,
                "artists": normalized_artists,
                "source": str(song.get("source") or "manual"),
            }
        catalog["_meta"].setdefault("version", CATALOG_VERSION)
        catalog["_meta"].setdefault("updated_at", 0)
        catalog["_meta"].setdefault("seed_hash", "")
        return catalog

    catalog = empty_catalog()
    for artist_name, titles in data.items():
        if not isinstance(titles, list):
            continue
        key = normalize_artist_key(artist_name)
        if not key:
            continue
        catalog["artists"][key] = {
            "display_name": display_name_for_key(artist_name),
            "aliases": [],
            "songs": [],
        }
        for title in titles:
            if not isinstance(title, str) or not title.strip():
                continue
            title = title.strip()
            song_id = make_song_id(title, [key])
            catalog["songs"][song_id] = {
                "title": title,
                "artists": [key],
                "source": "manual",
            }
            catalog["artists"][key]["songs"].append(song_id)
    return catalog


_catalog_cache = {"signature": None, "data": None}


def invalidate_catalog_cache():
    _catalog_cache["signature"] = None
    _catalog_cache["data"] = None


def load_catalog():
    try:
        stat = os.stat(CATALOG_FILE)
        signature = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        signature = ("seed", compute_seed_hash())
        if _catalog_cache["signature"] == signature and _catalog_cache["data"] is not None:
            return _catalog_cache["data"]
        catalog = empty_catalog()
        merge_seed_into_catalog(catalog)
        _catalog_cache["signature"] = signature
        _catalog_cache["data"] = catalog
        return catalog

    if _catalog_cache["signature"] == signature and _catalog_cache["data"] is not None:
        return _catalog_cache["data"]

    raw = load_json_file(CATALOG_FILE, None)
    if raw is None:
        signature = ("seed", compute_seed_hash())
        if _catalog_cache["signature"] == signature and _catalog_cache["data"] is not None:
            return _catalog_cache["data"]
        catalog = empty_catalog()
        merge_seed_into_catalog(catalog)
        _catalog_cache["signature"] = signature
        _catalog_cache["data"] = catalog
        return catalog

    catalog = normalize_catalog(raw)
    _catalog_cache["signature"] = signature
    _catalog_cache["data"] = catalog
    return catalog


def merge_seed_into_catalog(catalog):
    seed_hash = compute_seed_hash()
    if catalog.get("_meta", {}).get("seed_hash") == seed_hash and os.path.exists(CATALOG_FILE):
        return False

    changed = False
    seed_orders = {}
    for seed_artist, items in POPULAR_SONGS_BY_ARTIST.items():
        seed_key = normalize_artist_key(seed_artist)
        if not seed_key:
            continue
        seed_orders.setdefault(seed_key, [])

        if seed_key not in catalog["artists"]:
            catalog["artists"][seed_key] = {
                "display_name": display_name_for_key(seed_artist),
                "aliases": [],
                "songs": [],
            }
            changed = True
        artist_obj = catalog["artists"][seed_key]
        if not artist_obj.get("display_name"):
            artist_obj["display_name"] = display_name_for_key(seed_artist)
            changed = True

        for item in items:
            if isinstance(item, dict):
                title = str(item.get("title") or "").strip()
                if not title:
                    continue
                raw_artists = item.get("artists") or [seed_artist]
                explicit_id = item.get("id")
            else:
                title = str(item).strip()
                if not title:
                    continue
                raw_artists = [seed_artist]
                explicit_id = None

            artist_keys = [seed_key]
            for name in raw_artists:
                key = normalize_artist_key(str(name))
                if key and key not in artist_keys:
                    artist_keys.append(key)
                if key and key not in catalog["artists"]:
                    catalog["artists"][key] = {
                        "display_name": str(name).strip() or display_name_for_key(key),
                        "aliases": [],
                        "songs": [],
                    }
                    changed = True

            song_id = make_song_id(title, artist_keys, explicit_id=explicit_id)
            if song_id not in seed_orders[seed_key]:
                seed_orders[seed_key].append(song_id)
            song = catalog["songs"].get(song_id)
            if song is None:
                catalog["songs"][song_id] = {
                    "title": title,
                    "artists": list(artist_keys),
                    "source": "seed",
                }
                changed = True
            else:
                if not song.get("title"):
                    song["title"] = title
                    changed = True
                existing_artists = song.get("artists")
                if not isinstance(existing_artists, list):
                    existing_artists = []
                for key in artist_keys:
                    if key not in existing_artists:
                        existing_artists.append(key)
                        changed = True
                song["artists"] = existing_artists
                if not song.get("source"):
                    song["source"] = "seed"
                    changed = True

            for key in artist_keys:
                songs = catalog["artists"][key].setdefault("songs", [])
                if song_id not in songs:
                    songs.append(song_id)
                    changed = True

    for artist_key, ordered_ids in seed_orders.items():
        artist_obj = catalog["artists"].get(artist_key)
        if not artist_obj:
            continue
        existing = artist_obj.get("songs", [])
        seen = set()
        new_order = []
        for song_id in ordered_ids:
            if song_id not in seen:
                seen.add(song_id)
                new_order.append(song_id)
        for song_id in existing:
            if song_id not in seen:
                seen.add(song_id)
                new_order.append(song_id)
        if new_order != existing:
            artist_obj["songs"] = new_order
            changed = True

    if changed:
        catalog.setdefault("_meta", {})
        catalog["_meta"]["version"] = CATALOG_VERSION
        catalog["_meta"]["updated_at"] = int(time.time())
        catalog["_meta"]["seed_hash"] = seed_hash
    return changed


def sync_catalog_with_seed():
    with file_lock(CATALOG_LOCK_FILE):
        raw = load_json_file(CATALOG_FILE, None)
        catalog = normalize_catalog(raw)
        if merge_seed_into_catalog(catalog):
            save_json_file(CATALOG_FILE, catalog)
            invalidate_catalog_cache()


def get_catalog_entries_for_artist(artist_name):
    catalog = load_catalog()
    key = normalize_artist_key(artist_name)
    if not key:
        return []

    artist = catalog["artists"].get(key)
    if artist is None:
        for candidate_key, candidate in catalog["artists"].items():
            aliases = {normalize_artist_key(a) for a in candidate.get("aliases", [])}
            if key in aliases:
                key = candidate_key
                artist = candidate
                break
    if artist is None:
        return []

    display_name = artist.get("display_name") or display_name_for_key(key)
    entries = []
    for song_id in artist.get("songs", []):
        song = catalog["songs"].get(song_id)
        if not song:
            continue
        title = str(song.get("title") or "").strip()
        if not title:
            continue
        entries.append({
            "id": song_id,
            "title": title,
            "artists": list(song.get("artists") or []),
            "label": f"{display_name} - {title}",
            "source": song.get("source") or "catalog",
        })
    return entries


def canonical_artist_display(artist_name):
    clean = (artist_name or "").strip()
    if not clean:
        return clean
    catalog = load_catalog()
    key = normalize_artist_key(clean)
    artist = catalog["artists"].get(key)
    if artist and artist.get("display_name"):
        return artist["display_name"]
    for candidate in catalog["artists"].values():
        aliases = {normalize_artist_key(a) for a in candidate.get("aliases", [])}
        if key in aliases and candidate.get("display_name"):
            return candidate["display_name"]
    return clean


def load_artist_cache():
    return load_json_file(ARTIST_CACHE_FILE, {})


def save_artist_cache(cache):
    save_json_file(ARTIST_CACHE_FILE, cache)


def fetch_popular_songs_from_gemini(artist_name):
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None

    prompt = (
        f"Sebutkan 6 sampai 10 judul lagu PALING VIRAL dan TERKENAL dari artis/band \"{artist_name}\". "
        "Balas HANYA dengan array JSON berisi string judul lagu saja, tanpa nama artis, "
        "tanpa nomor urut, tanpa penjelasan tambahan."
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "maxOutputTokens": 400,
            "responseMimeType": "application/json",
        },
    }

    try:
        req = urllib.request.Request(
            GEMINI_API_URL,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read().decode("utf-8")

        data = json.loads(raw)
        text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
        ).strip()

        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()

        parsed = json.loads(text)
        if isinstance(parsed, list):
            titles = [str(t).strip() for t in parsed if str(t).strip()]
            return titles[:10] if titles else None
    except Exception:
        return None
    return None


def make_popular_entry(title, artist_display, song_id=None, source="gemini"):
    title = (title or "").strip()
    if not title:
        return None
    display = canonical_artist_display(artist_display) or artist_display
    return {
        "id": song_id,
        "title": title,
        "artists": [normalize_artist_key(display)],
        "label": f"{display} - {title}",
        "source": source,
    }


def cache_entry_is_fresh(entry, now):
    if not isinstance(entry, dict):
        return False
    status = entry.get("status", "ok")
    updated_at = int(entry.get("updated_at", 0) or 0)
    ttl = ARTIST_CACHE_TTL_SECONDS if status == "ok" else ARTIST_NEGATIVE_TTL_SECONDS
    return updated_at > 0 and (now - updated_at) < ttl


def entries_from_cache(cached_entry, artist_display):
    if isinstance(cached_entry, list):
        titles = cached_entry
    elif isinstance(cached_entry, dict):
        titles = cached_entry.get("songs", [])
    else:
        return []
    if not isinstance(titles, list):
        return []
    entries = []
    for title in titles:
        entry = make_popular_entry(title, artist_display, source="cache")
        if entry:
            entries.append(entry)
    return entries


def get_popular_songs_for_artist(artist_name):
    artist_clean = (artist_name or "").strip()
    if not artist_clean:
        return []

    catalog_entries = get_catalog_entries_for_artist(artist_clean)
    if catalog_entries:
        return catalog_entries

    artist_key = normalize_artist_key(artist_clean)
    now = int(time.time())

    with file_lock(ARTIST_CACHE_LOCK_FILE):
        cache = load_artist_cache()
        cached_entry = cache.get(artist_key)
        if isinstance(cached_entry, list):
            return entries_from_cache(cached_entry, artist_clean)
        if cache_entry_is_fresh(cached_entry, now):
            return entries_from_cache(cached_entry, artist_clean)

    if not os.environ.get("GEMINI_API_KEY", "").strip():
        return []

    fetched = fetch_popular_songs_from_gemini(artist_clean)

    with file_lock(ARTIST_CACHE_LOCK_FILE):
        cache = load_artist_cache()
        if fetched:
            cache[artist_key] = {
                "songs": fetched,
                "status": "ok",
                "updated_at": int(time.time()),
            }
            save_artist_cache(cache)
            return entries_from_cache(cache[artist_key], artist_clean)

        cache[artist_key] = {
            "songs": [],
            "status": "error",
            "updated_at": int(time.time()),
        }
        save_artist_cache(cache)
        return []


def get_playlists_dict():
    data = load_json_file(PLAYLISTS_FILE, {})
    if isinstance(data, dict) and isinstance(data.get("playlists"), dict):
        return data["playlists"]
    if isinstance(data, dict):
        return {k: v for k, v in data.items() if isinstance(v, list)}
    return {}


def save_playlists_dict(pl_dict):
    save_json_file(PLAYLISTS_FILE, {"playlists": pl_dict})


SOURCE_TRACE_PATTERN = re.compile(
    r"<\s*/?\s*(?:img|a|div|span|script|iframe|br|p)\b|"
    r"https?://|www\.|blogspot|chord\s*tela|telabox",
    re.I,
)


def clean_source_traces(text):
    """Buang tag HTML/URL jejak sumber dari chord/lirik."""
    return "\n".join(line for line in text.split("\n") if not SOURCE_TRACE_PATTERN.search(line))


def parse_song_file(filename):
    song_id = filename[:-4] if filename.endswith(".txt") else filename
    filepath = os.path.join(SONGS_DIR, filename)
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        raw_content = f.read()

    lines = raw_content.splitlines()
    title = song_id
    artist = ""

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("artist:") and not artist:
            artist = stripped.split(":", 1)[1].strip()
        elif stripped.lower().startswith("title:"):
            parsed_title = stripped.split(":", 1)[1].strip()
            if parsed_title:
                title = parsed_title

    if not artist and " - " in song_id:
        parts = song_id.split(" - ", 1)
        artist = parts[0].strip()

    artist = canonical_artist_display(artist)
    if title == song_id and " - " in song_id:
        raw_artist, raw_title = song_id.split(" - ", 1)
        title = f"{canonical_artist_display(raw_artist)} - {raw_title.strip()}"

    body_text = clean_source_traces(raw_content.strip() or raw_content)
    lyric_lines = [ln.strip() for ln in body_text.splitlines() if ln.strip()]

    return {
        "id": song_id,
        "filename": filename,
        "title": title,
        "artist": artist,
        "content": body_text,
        "lyric_lines": lyric_lines,
        "raw": raw_content,
    }


def list_all_songs():
    songs = []
    if not os.path.exists(SONGS_DIR):
        return songs
    for fname in sorted(os.listdir(SONGS_DIR)):
        if fname.endswith(".txt"):
            songs.append(parse_song_file(fname))
    return songs


def song_sync_item(song):
    """Metadata ringan satu lagu untuk sinkronisasi offline."""
    filepath = os.path.join(SONGS_DIR, song["filename"])
    try:
        updated = int(os.path.getmtime(filepath))
    except OSError:
        updated = 0
    return {
        "id": song["id"],
        "filename": song["filename"],
        "title": song["title"],
        "artist": song["artist"],
        "updated": updated,
        "hash": hashlib.sha1(song["raw"].encode("utf-8", "ignore")).hexdigest(),
    }


def build_sync_manifest():
    """Daftar lagu + versi global, tanpa isi chord (payload kecil)."""
    items = [song_sync_item(song) for song in list_all_songs()]
    items.sort(key=lambda item: item["id"].lower())
    fingerprint_src = json.dumps(
        [
            [item["id"], item["filename"], item["title"], item["artist"], item["hash"]]
            for item in items
        ],
        ensure_ascii=False,
    )
    version = hashlib.sha1(fingerprint_src.encode("utf-8")).hexdigest()[:16]
    return {
        "version": version,
        "count": len(items),
        "generated_at": int(time.time()),
        "songs": items,
    }


def append_search_log(query, source="search_miss", artist=""):
    clean_q = (query or "").strip()
    if not clean_q:
        return []
    with file_lock(SEARCH_REQUESTS_LOCK_FILE):
        logs = load_json_file(SEARCH_REQUESTS_FILE, [])
        key = clean_q.lower()
        matched = None
        for entry in logs:
            if entry.get("query", "").lower() == key and entry.get("source") == source:
                matched = entry
                break

        now_ts = int(time.time())
        if matched:
            matched["count"] = int(matched.get("count", 1)) + 1
            matched["last_searched"] = now_ts
            if artist and not matched.get("artist"):
                matched["artist"] = artist
        else:
            logs.append({
                "query": clean_q,
                "artist": (artist or "").strip(),
                "source": source,
                "count": 1,
                "last_searched": now_ts,
            })

        logs.sort(key=lambda x: (-int(x.get("count", 0)), -int(x.get("last_searched", 0))))
        save_json_file(SEARCH_REQUESTS_FILE, logs)
        return logs


def format_song_display(artist_name, song_title):
    a = canonical_artist_display(artist_name)
    t = (song_title or "").strip()
    if not a:
        return t
    a_low = a.lower()
    t_low = t.lower()
    if t_low.startswith(a_low + " - "):
        return t
    if t_low == a_low:
        return a
    return f"{a} - {t}"


def build_related_items(current_song_id, current_artist, all_songs):
    current_artists = split_artists(current_artist)
    current_artists_lower = {normalize_artist_key(a) for a in current_artists}
    items = []
    seen_song_names = set()
    seen_catalog_ids = set()

    current_low = (current_song_id or "").lower()
    if " - " in current_low:
        seen_song_names.add(current_low.split(" - ", 1)[1].strip())
    else:
        seen_song_names.add(current_low)

    if not current_artists_lower:
        return items

    local_song_keys = set()
    for s in all_songs:
        if s["id"] == current_song_id:
            continue
        raw_title = s["title"]
        short_song = raw_title.split(" - ", 1)[1].strip() if " - " in raw_title else raw_title
        title_key = short_song.lower()
        for artist_part in split_artists((s.get("artist") or "").strip()):
            local_song_keys.add((normalize_artist_key(artist_part), title_key))

    local_count = 0
    for s in all_songs:
        if local_count >= MAX_RELATED_LOCAL:
            break
        if s["id"] == current_song_id:
            continue
        s_artist = (s.get("artist") or "").strip()
        s_artists_lower = {normalize_artist_key(a) for a in split_artists(s_artist)}
        if not (s_artists_lower & current_artists_lower):
            continue

        raw_title = s["title"]
        short_song = raw_title.split(" - ", 1)[1].strip() if " - " in raw_title else raw_title
        key = short_song.lower()
        if key in seen_song_names:
            continue
        seen_song_names.add(key)
        items.append({
            "title": format_song_display(s_artist, short_song),
            "exists": True,
            "url": f"/song/{quote(s['filename'])}",
        })
        local_count += 1

    for artist_name in current_artists:
        if len(items) >= MAX_RELATED_TOTAL:
            break
        popular_entries = get_popular_songs_for_artist(artist_name)
        artist_display = canonical_artist_display(artist_name)
        per_artist = 0
        for entry in popular_entries:
            if len(items) >= MAX_RELATED_TOTAL or per_artist >= MAX_RELATED_POPULAR_PER_ARTIST:
                break
            title = (entry.get("title") or "").strip()
            if not title:
                continue
            entry_id = entry.get("id")
            key = title.lower()
            entry_artists = {normalize_artist_key(a) for a in entry.get("artists", [])}
            if any((artist_key, key) in local_song_keys for artist_key in entry_artists):
                continue
            if entry_id and entry_id in seen_catalog_ids:
                continue
            if key in seen_song_names:
                continue
            if entry_id:
                seen_catalog_ids.add(entry_id)
            seen_song_names.add(key)
            full_label = entry.get("label") or format_song_display(artist_display, title)
            items.append({
                "title": full_label,
                "exists": False,
                "url": f"/coming-soon?song={quote(full_label)}&artist={quote(artist_display)}",
            })
            per_artist += 1

    return items


@app.route("/")
def index():
    songs = list_all_songs()
    playlists = get_playlists_dict()
    return render_template("index.html", songs=songs, playlists=playlists)


@app.route("/add")
def add_page():
    return render_template("add.html")


@app.route("/coming-soon")
def coming_soon_page():
    song_label = unquote((request.args.get("song") or "").strip()) or "Lagu Pilihan"
    artist_label = unquote((request.args.get("artist") or "").strip())
    append_search_log(song_label, source="coming_soon_page", artist=artist_label)
    return render_template("coming_soon.html", song_label=song_label, artist_label=artist_label)


@app.route("/song/<path:song_id>")
def song_detail(song_id):
    safe_name = os.path.basename(unquote(song_id))
    if not safe_name.endswith(".txt"):
        safe_name = f"{safe_name}.txt"
    filepath = os.path.join(SONGS_DIR, safe_name)
    if not os.path.exists(filepath):
        return "Lagu tidak ditemukan", 404

    song = parse_song_file(safe_name)
    all_songs = list_all_songs()
    related_items = build_related_items(song["id"], song["artist"], all_songs)

    return render_template(
        "song.html",
        song_id=song["id"],
        title=song["title"],
        artist=song["artist"],
        content=song["content"],
        related_items=related_items,
    )


@app.route("/api/songs", methods=["GET"])
def api_get_songs():
    q = (request.args.get("q") or "").strip().lower()
    songs = list_all_songs()
    if not q:
        return jsonify({"ok": True, "songs": songs})

    results = []
    for s in songs:
        haystack_title = f"{s['title']} {s['artist']} {s['id']}".lower()
        matched_snippet = ""
        for line in s["content"].splitlines():
            if q in line.lower():
                matched_snippet = line.strip()
                break
        if q in haystack_title or matched_snippet:
            item = dict(s)
            item["snippet"] = matched_snippet
            results.append(item)

    return jsonify({"ok": True, "songs": results})


@app.route("/api/sync/manifest", methods=["GET"])
def api_sync_manifest():
    payload = {"ok": True}
    payload.update(build_sync_manifest())
    resp = jsonify(payload)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/sync/song/<path:song_id>", methods=["GET"])
def api_sync_song(song_id):
    safe_name = os.path.basename(unquote(song_id))
    if not safe_name.endswith(".txt"):
        safe_name = f"{safe_name}.txt"
    filepath = os.path.join(SONGS_DIR, safe_name)
    if not os.path.exists(filepath):
        return jsonify({"ok": False, "error": "Lagu tidak ditemukan"}), 404

    song = parse_song_file(safe_name)
    item = dict(song_sync_item(song))
    item["content"] = song["content"]
    resp = jsonify({"ok": True, "song": item})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/sync/bundle", methods=["GET"])
def api_sync_bundle():
    manifest = build_sync_manifest()
    client_version = (request.args.get("version") or "").strip()
    resp = None

    if client_version and client_version == manifest["version"]:
        resp = jsonify(
            {
                "ok": True,
                "unchanged": True,
                "version": manifest["version"],
                "count": manifest["count"],
            }
        )
    else:
        songs = []
        for song in list_all_songs():
            item = dict(song_sync_item(song))
            item["content"] = song["content"]
            songs.append(item)
        songs.sort(key=lambda item: item["id"].lower())
        resp = jsonify(
            {
                "ok": True,
                "unchanged": False,
                "version": manifest["version"],
                "count": manifest["count"],
                "generated_at": manifest["generated_at"],
                "songs": songs,
            }
        )

    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/songs", methods=["POST"])
def api_add_song():
    payload = request.get_json(silent=True) or {}
    title = (payload.get("title") or "").strip()
    artist = (payload.get("artist") or "").strip()
    content = clean_source_traces((payload.get("content") or "").strip())
    if not title or not content:
        return jsonify({"ok": False, "error": "Judul dan isi chord/lirik wajib diisi"}), 400

    base_label = f"{artist} - {title}" if artist else title
    slug = re.sub(r"[^a-zA-Z0-9._ -]+", "", base_label).strip() or f"song_{int(time.time())}"

    filename = f"{slug}.txt"
    filepath = os.path.join(SONGS_DIR, filename)
    counter = 2
    while os.path.exists(filepath):
        filename = f"{slug} ({counter}).txt"
        filepath = os.path.join(SONGS_DIR, filename)
        counter += 1

    header = f"{artist} - {title}\n\n" if artist else f"{title}\n\n"
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(header + content + "\n")

    return jsonify({"ok": True, "song": parse_song_file(filename)})


@app.route("/api/playlists", methods=["GET", "POST"])
def api_playlists():
    if request.method == "GET":
        return jsonify({"ok": True, "playlists": get_playlists_dict()})

    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "Nama playlist wajib diisi"}), 400

    with file_lock(PLAYLISTS_LOCK_FILE):
        pl_dict = get_playlists_dict()
        existing_key = next((k for k in pl_dict if k.lower() == name.lower()), None)
        final_name = existing_key or name
        if final_name not in pl_dict:
            pl_dict[final_name] = []
            save_playlists_dict(pl_dict)

    return jsonify({"ok": True, "name": final_name, "playlists": pl_dict})


@app.route("/api/playlists/items", methods=["POST"])
def api_playlist_items():
    payload = request.get_json(silent=True) or {}
    pl_name = (payload.get("playlist") or "").strip()
    filenames = payload.get("filenames")
    if not pl_name or not isinstance(filenames, list):
        return jsonify({"ok": False, "error": "Data playlist atau daftar lagu tidak valid"}), 400

    with file_lock(PLAYLISTS_LOCK_FILE):
        pl_dict = get_playlists_dict()
        cleaned_files = []
        seen = set()
        for fn in filenames:
            if isinstance(fn, str) and fn.strip() and fn not in seen:
                seen.add(fn)
                cleaned_files.append(fn)

        pl_dict[pl_name] = cleaned_files
        save_playlists_dict(pl_dict)
    return jsonify({"ok": True, "playlists": pl_dict})


@app.route("/api/play-count", methods=["POST"])
def record_play_count():
    payload = request.get_json(silent=True) or {}
    song_id = (payload.get("song_id") or "").strip()
    title = (payload.get("title") or "").strip()
    artist = (payload.get("artist") or "").strip()
    if not song_id:
        return jsonify({"ok": False, "error": "song_id wajib ada"}), 400

    with file_lock(PLAY_COUNTS_LOCK_FILE):
        counts = load_json_file(PLAY_COUNTS_FILE, {})
        item = counts.get(song_id, {
            "song_id": song_id,
            "title": title or song_id,
            "artist": artist or "",
            "plays": 0,
            "last_played": 0,
        })
        item["plays"] = int(item.get("plays", 0)) + 1
        item["last_played"] = int(time.time())
        if title:
            item["title"] = title
        if artist:
            item["artist"] = artist
        counts[song_id] = item
        save_json_file(PLAY_COUNTS_FILE, counts)

        ranked = sorted(
            counts.values(),
            key=lambda x: (-int(x.get("plays", 0)), -int(x.get("last_played", 0))),
        )
    return jsonify({"ok": True, "plays": item["plays"], "top_charts": ranked[:20]})


@app.route("/api/top-charts", methods=["GET"])
def get_top_charts():
    counts = load_json_file(PLAY_COUNTS_FILE, {})
    ranked = sorted(
        counts.values(),
        key=lambda x: (-int(x.get("plays", 0)), -int(x.get("last_played", 0))),
    )
    return jsonify({"ok": True, "top_charts": ranked[:20]})


@app.route("/api/search-log", methods=["POST"])
def log_search_request():
    payload = request.get_json(silent=True) or {}
    query = (payload.get("query") or "").strip()
    source = (payload.get("source") or "search_miss").strip()
    artist = (payload.get("artist") or "").strip()
    if not query:
        return jsonify({"ok": False, "error": "query kosong"}), 400

    logs = append_search_log(query, source=source, artist=artist)
    return jsonify({"ok": True, "total_logged": len(logs)})


@app.route("/sw.js")
def service_worker():
    resp = send_from_directory(
        os.path.join(BASE_DIR, "static"), "sw.js", mimetype="text/javascript"
    )
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/songs/<path:filename>")
def serve_song_file(filename):
    return send_from_directory(SONGS_DIR, filename)


try:
    sync_catalog_with_seed()
except Exception:
    pass



@app.route("/api/add-chordtela", methods=["POST"])
def api_add_chordtela():
    payload = request.get_json(silent=True) or {}
    url = payload.get("url")
    if not url or "chordtela.com" not in url.lower():
        return jsonify({"ok": False, "error": "URL ChordTela tidak valid"}), 400
    
    # Logic from test_fetch_route_logic.py
    import urllib.request, re, html
    from fetch_ug_song import expand_repeats, tidy, strip_duplicate_title, safe_filename, normalized, existing_songs
    
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/121.0.0.0",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            html_doc = resp.read().decode("utf-8", "replace")
    except Exception as e:
        return jsonify({"ok": False, "error": f"Gagal mengunduh: {e}"}), 500

    m_title = re.search(r'<h1[^>]*class=[\"\'][^\"\']*title[^\"\']*[\"\'][^>]*>(.*?)</h1>', html_doc, re.I | re.S)
    if not m_title:
        m_title = re.search(r'<h1[^>]*>(.*?)</h1>', html_doc, re.I | re.S)
    
    title_raw = re.sub(r'<[^>]+>', '', m_title.group(1)).strip() if m_title else ""
    
    clean_title_str = title_raw
    for prefix in ["Chord Dasar Kunci Gitar", "Chord Kunci Gitar", "Kunci Gitar", "Chord"]:
        if clean_title_str.lower().startswith(prefix.lower()):
            clean_title_str = clean_title_str[len(prefix):].strip()
    
    artist, title = "", clean_title_str
    if " - " in clean_title_str:
        p1, p2 = clean_title_str.split(" - ", 1)
        artist, title = p1.strip(), p2.strip()
        
    m_cont = re.search(r'<div[^>]*class=[\"\'][^\"\']*\bconte\b[^\"\']*[\"\'][^>]*>(.*?)(?:<div[^>]*class=[\"\'][^\"\']*post-footer|</body>)', html_doc, re.I | re.S)
    if not m_cont:
        m_cont = re.search(r'<div[^>]*class=[\"\'][^\"\']*\bentry-content\b[^\"\']*[\"\'][^>]*>(.*?)(?:<div[^>]*class=[\"\'][^\"\']*post-footer|</body>)', html_doc, re.I | re.S)
    raw_body = m_cont.group(1) if m_cont else html_doc
    
    raw_body = re.sub(r'<script\b[^>]*>.*?</script>', '', raw_body, flags=re.I | re.S)
    raw_body = re.sub(r'<style\b[^>]*>.*?</style>', '', raw_body, flags=re.I | re.S)
    raw_body = re.sub(r'<div[^>]*class=[\"\'][^\"\']*\badstela[^\"]*[\"\'][^>]*>.*?</div>', '', raw_body, flags=re.I | re.S)
    
    text = re.sub(r'<br\s*/?>', '\n', raw_body, flags=re.I)
    text = re.sub(r'</?(?:div|p|span|b|i|strong|em|u|a|center|ul|li|table|tr|td)\b[^>]*>', '', text, flags=re.I)
    text = re.sub(r'<[^>]+>', '', text)
    text = html.unescape(text)
    text = text.replace('\r\n', '\n').replace('\r', '\n').replace('\u00a0', ' ')
    
    lines = [l.rstrip() for l in text.split('\n') if any(c.isalnum() for c in l)]
    
    expanded, notes = expand_repeats(lines, expand=True, bare_expand=True)
    joined = tidy('\n'.join(expanded))
    joined, artist = strip_duplicate_title(joined, artist, title)
    final_text = tidy(joined)
    
    if not final_text:
        return jsonify({"ok": False, "error": "Gagal mengekstrak isi lagu"}), 500
        
    known = existing_songs()
    keys = {normalized(f"{artist} - {title}"), normalized((artist or "") + title), normalized(title)}
    if next((known[k] for k in keys if k in known), None):
        return jsonify({"ok": False, "error": "Lagu sudah ada"}), 400
        
    filename = safe_filename(f"{artist} - {title}") + ".txt"
    with open(os.path.join(SONGS_DIR, filename), "w", encoding="utf-8") as f:
        f.write(f"{artist} - {title}\n\n{final_text}\n")
        
    subprocess.run([SYNC_SCRIPT, "--once"], cwd=BASE_DIR, check=False)
    
    return jsonify({"ok": True, "song": parse_song_file(filename)})
@app.route("/api/add-chordtela", methods=["POST"])
def api_add_chordtela():
    payload = request.get_json(silent=True) or {}
    url = payload.get("url")
    if not url or "chordtela.com" not in url.lower():
        return jsonify({"ok": False, "error": "URL ChordTela tidak valid"}), 400
    
    import urllib.request, re, html
    from fetch_ug_song import expand_repeats, tidy, strip_duplicate_title, safe_filename, normalized, existing_songs
    
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/121.0.0.0",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            html_doc = resp.read().decode("utf-8", "replace")
    except Exception as e:
        return jsonify({"ok": False, "error": f"Gagal mengunduh: {e}"}), 500

    m_title = re.search(r'<h1[^>]*class=["'][^"']*title[^"']*["'][^>]*>(.*?)</h1>', html_doc, re.I | re.S)
    if not m_title:
        m_title = re.search(r'<h1[^>]*>(.*?)</h1>', html_doc, re.I | re.S)
    
    title_raw = re.sub(r'<[^>]+>', '', m_title.group(1)).strip() if m_title else ""
    
    clean_title_str = title_raw
    for prefix in ["Chord Dasar Kunci Gitar", "Chord Kunci Gitar", "Kunci Gitar", "Chord"]:
        if clean_title_str.lower().startswith(prefix.lower()):
            clean_title_str = clean_title_str[len(prefix):].strip()
    
    artist, title = "", clean_title_str
    if " - " in clean_title_str:
        p1, p2 = clean_title_str.split(" - ", 1)
        artist, title = p1.strip(), p2.strip()
        
    m_cont = re.search(r'<div[^>]*class=["'][^"']*conte[^"']*["'][^>]*>(.*?)(?:<div[^>]*class=["'][^"']*post-footer|</body>)', html_doc, re.I | re.S)
    if not m_cont:
        m_cont = re.search(r'<div[^>]*class=["'][^"']*entry-content[^"']*["'][^>]*>(.*?)(?:<div[^>]*class=["'][^"']*post-footer|</body>)', html_doc, re.I | re.S)
    raw_body = m_cont.group(1) if m_cont else html_doc
    
    raw_body = re.sub(r'<script[^>]*>.*?</script>', '', raw_body, flags=re.I | re.S)
    raw_body = re.sub(r'<style[^>]*>.*?</style>', '', raw_body, flags=re.I | re.S)
    raw_body = re.sub(r'<div[^>]*class=["'][^"']*adstela[^"]*["'][^>]*>.*?</div>', '', raw_body, flags=re.I | re.S)
    
    text = re.sub(r'<br\s*/?>', '
', raw_body, flags=re.I)
    text = re.sub(r'</?(?:div|p|span|b|i|strong|em|u|a|center|ul|li|table|tr|td)[^>]*>', '', text, flags=re.I)
    text = re.sub(r'<[^>]+>', '', text)
    text = html.unescape(text)
    text = text.replace('
', '
').replace('', '
').replace(' ', ' ')
    
    lines = [l.rstrip() for l in text.split('
') if any(c.isalnum() for c in l)]
    
    expanded, notes = expand_repeats(lines, expand=True, bare_expand=True)
    joined = tidy('\n'.join(expanded))
    joined, artist = strip_duplicate_title(joined, artist, title)
    final_text = tidy(joined)
    
    if not final_text:
        return jsonify({"ok": False, "error": "Gagal mengekstrak isi lagu"}), 500
        
    known = existing_songs()
    keys = {normalized(f"{artist} - {title}"), normalized((artist or "") + title), normalized(title)}
    if next((known[k] for k in keys if k in known), None):
        return jsonify({"ok": False, "error": "Lagu sudah ada"}), 400
        
    filename = safe_filename(f"{artist} - {title}") + ".txt"
    with open(os.path.join(SONGS_DIR, filename), "w", encoding="utf-8") as f:
        f.write(f"{artist} - {title}\n\n{final_text}\n")
        
    subprocess.run([SYNC_SCRIPT, "--once"], cwd=BASE_DIR, check=False)
    
    return jsonify({"ok": True, "song": parse_song_file(filename)})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
