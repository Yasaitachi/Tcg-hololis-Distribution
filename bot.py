import io
import json
import os
import urllib.request
from collections import Counter
from functools import lru_cache

import discord
from discord import app_commands
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont


load_dotenv()

intents = discord.Intents.default()
intents.members = True
bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)

REGION_ROLE_NAMES = (
    "那須エリア",
    "県央エリア",
    "県東エリア",
    "日光エリア",
    "県南エリア",
)

DEFAULT_REGION_ROLE_IDS = {
    "那須エリア": 1584017762555138208,
    "県央エリア": 1584018067892211774,
    "県東エリア": 1584018121029591130,
    "日光エリア": 1584018020320280606,
    "県南エリア": 1584018179406037104,
}

ROLE_ID_ENV_NAMES = {
    "那須エリア": "NASU_ROLE_ID",
    "県央エリア": "KENOU_ROLE_ID",
    "県東エリア": "KENTOH_ROLE_ID",
    "日光エリア": "NIKKO_ROLE_ID",
    "県南エリア": "KENNAN_ROLE_ID",
}


def region_role_ids() -> dict[str, int]:
    return {
        region: int(os.getenv(ROLE_ID_ENV_NAMES[region], str(default_id)))
        for region, default_id in DEFAULT_REGION_ROLE_IDS.items()
    }

def heat_color(count: int, maximum: int) -> tuple[int, int, int]:
    if maximum <= 0 or count <= 0:
        return (225, 225, 225)

    ratio = min(count / maximum, 1.0)
    # Light gray -> pale yellow -> orange -> red.
    stops = (
        (0.0, (225, 225, 225)),
        (0.25, (255, 245, 157)),
        (0.60, (251, 140, 0)),
        (1.0, (211, 47, 47)),
    )
    for (start_ratio, start), (end_ratio, end) in zip(stops, stops[1:]):
        if ratio <= end_ratio:
            local = (ratio - start_ratio) / (end_ratio - start_ratio)
            return tuple(round(a + (b - a) * local) for a, b in zip(start, end))
    return stops[-1][1]


REGION_MUNICIPALITIES = {
    "那須エリア": {
        "大田原市", "那須塩原市", "那須町", "那珂川町",
    },
    "県央エリア": {
        "宇都宮市", "鹿沼市", "上三川町", "下野市", "壬生町",
        "真岡市", "益子町", "市貝町", "芳賀町",
    },
    "県東エリア": {
        "さくら市", "矢板市", "那須烏山市", "高根沢町", "茂木町",
    },
    "日光エリア": {
        "日光市", "塩谷町",
    },
    "県南エリア": {
        "足利市", "佐野市", "栃木市", "小山市", "野木町",
    },
}

MUNICIPALITY_GEOJSON_API = "https://api.github.com/repos/niiyz/JapanCityGeoJson/contents/geojson/09"
MUNICIPALITY_GEOJSON_RAW = "https://raw.githubusercontent.com/niiyz/JapanCityGeoJson/master/"


@lru_cache(maxsize=1)
def fetch_municipality_features() -> tuple[dict, ...]:
    request = urllib.request.Request(
        MUNICIPALITY_GEOJSON_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Tcg-hololis-Distribution"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        entries = json.load(response)

    features = []
    for entry in entries:
        if not entry["name"].endswith(".json"):
            continue
        url = MUNICIPALITY_GEOJSON_RAW + entry["path"]
        with urllib.request.urlopen(url, timeout=30) as response:
            collection = json.load(response)
        features.extend(collection.get("features", []))
    return tuple(features)


def geometry_rings(geometry: dict):
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"][0]]
    if geometry["type"] == "MultiPolygon":
        return [polygon[0] for polygon in geometry["coordinates"]]
    return []


def municipality_name(feature: dict) -> str:
    properties = feature.get("properties", {})
    return properties.get("N03_004") or properties.get("N03_003") or ""


def fallback_region(coordinates) -> str:
    lon = sum(point[0] for point in coordinates) / len(coordinates)
    lat = sum(point[1] for point in coordinates) / len(coordinates)
    if lat >= 36.78:
        return "那須エリア"
    if lon < 139.78 and lat >= 36.55:
        return "日光エリア"
    if lon >= 140.08:
        return "県東エリア"
    if lat < 36.42:
        return "県南エリア"
    return "県央エリア"


def create_region_map(counts: dict[str, int]) -> io.BytesIO:
    features = fetch_municipality_features()
    maximum = max(counts.values(), default=0)
    region_colors = {
        region: heat_color(counts.get(region, 0), maximum)
        for region in REGION_ROLE_NAMES
    }
    municipality_region = {
        municipality: region
        for region, municipalities in REGION_MUNICIPALITIES.items()
        for municipality in municipalities
    }

    all_coordinates = []
    prepared = []
    for feature in features:
        name = municipality_name(feature)
        if not name:
            continue
        for ring in geometry_rings(feature["geometry"]):
            if ring:
                region = municipality_region.get(name, fallback_region(ring))
                prepared.append((region, ring))
                all_coordinates.extend(ring)
    if not all_coordinates:
        raise RuntimeError("栃木県の市町村境界データを取得できませんでした")

    longitudes = [coordinate[0] for coordinate in all_coordinates]
    latitudes = [coordinate[1] for coordinate in all_coordinates]
    min_lon, max_lon = min(longitudes), max(longitudes)
    min_lat, max_lat = min(latitudes), max(latitudes)

    width, height = 760, 820
    padding = 45
    drawable_width = width - 2 * padding
    drawable_height = height - 2 * padding
    scale = min(drawable_width / (max_lon - min_lon), drawable_height / (max_lat - min_lat))
    offset_x = (width - (max_lon - min_lon) * scale) / 2
    offset_y = (height - (max_lat - min_lat) * scale) / 2

    def project(coordinate):
        lon, lat = coordinate
        return (
            round(offset_x + (lon - min_lon) * scale),
            round(height - offset_y - (lat - min_lat) * scale),
        )

    image = Image.new("RGB", (width, height), (248, 250, 252))
    draw = ImageDraw.Draw(image)
    for region, ring in prepared:
        points = [project(coordinate) for coordinate in ring]
        draw.polygon(points, fill=region_colors[region])
        draw.line(points + [points[0]], fill=(245, 245, 245), width=2)

    font_paths = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
    )
    font = None
    for font_path in font_paths:
        try:
            font = ImageFont.truetype(font_path, 18)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()

    label_points = {
        "那須エリア": (0.62, 0.18),
        "県央エリア": (0.43, 0.46),
        "県東エリア": (0.70, 0.48),
        "日光エリア": (0.28, 0.64),
        "県南エリア": (0.55, 0.78),
    }
    for region, (x_ratio, y_ratio) in label_points.items():
        x = round(width * x_ratio)
        y = round(height * y_ratio)
        draw.text((x + 1, y + 1), region, font=font, fill=(50, 50, 50), anchor="mm")
        draw.text((x, y), region, font=font, fill=(255, 255, 255), anchor="mm")

    output = io.BytesIO()
    image.save(output, format="PNG")
    output.seek(0)
    return output


@tree.command(name="地域分布", description="地域ロール別のメンバー分布を地図で表示します")
async def region_distribution(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)

    role_counts = Counter()
    role_ids = region_role_ids()
    region_by_role_id = {role_id: region for region, role_id in role_ids.items()}

    async for member in interaction.guild.fetch_members(limit=None):
        if member.bot:
            continue
        member_region_roles = [
            region_by_role_id[role.id]
            for role in member.roles
            if role.id in region_by_role_id
        ]
        if member_region_roles:
            role_counts[member_region_roles[0]] += 1

    counts = {name: role_counts[name] for name in REGION_ROLE_NAMES}
    try:
        map_file = create_region_map(counts)
    except Exception as exc:
        await interaction.followup.send(f"地図の生成に失敗しました: {exc}", ephemeral=True)
        return

    lines = [f"{name}: {counts[name]}人" for name in REGION_ROLE_NAMES]
    embed = discord.Embed(title="栃木県地域分布", description="\n".join(lines), color=0x4CAF50)
    embed.set_image(url="attachment://tochigi_distribution.png")
    await interaction.followup.send(
        embed=embed,
        file=discord.File(map_file, filename="tochigi_distribution.png"),
    )


@bot.event
async def on_ready() -> None:
    if bot.user:
        print(f"Logged in as {bot.user}")
    if interaction_guild_id := os.getenv("GUILD_ID"):
        guild = discord.Object(id=int(interaction_guild_id))
        tree.copy_global_to(guild=guild)
        await tree.sync(guild=guild)
    else:
        await tree.sync()


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("DISCORD_TOKEN is not set")
    bot.run(token)
