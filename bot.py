import io
import os
from collections import Counter
from pathlib import Path

import discord
from discord import app_commands
from dotenv import load_dotenv
from PIL import Image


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

# Source colors used by the supplied Tochigi region illustration.
# (R, G, B, tolerance): region role.
# This approximation follows the illustration's major fill areas. If you replace
# the source map, update these mappings after sampling its fill colors.
SOURCE_COLORS = (
    ((103, 198, 51), 18, "那須エリア"),       # green
    ((137, 105, 204), 22, "県央エリア"),      # purple
    ((247, 145, 39), 18, "県央エリア"),       # orange
    ((83, 171, 210), 22, "日光エリア"),        # blue
    ((145, 144, 103), 22, "県東エリア"),      # gray-brown
    ((239, 94, 101), 22, "県南エリア"),       # red
)


def color_distance(pixel: tuple[int, int, int], source: tuple[int, int, int]) -> float:
    return sum((a - b) ** 2 for a, b in zip(pixel, source)) ** 0.5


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


def recolor_map(source_path: Path, counts: dict[str, int]) -> io.BytesIO:
    image = Image.open(source_path).convert("RGB")
    pixels = image.load()
    maximum = max(counts.values(), default=0)
    region_colors = {name: heat_color(counts.get(name, 0), maximum) for name in REGION_ROLE_NAMES}

    for y in range(image.height):
        for x in range(image.width):
            pixel = pixels[x, y]
            for source, tolerance, region in SOURCE_COLORS:
                if color_distance(pixel, source) <= tolerance:
                    pixels[x, y] = region_colors[region]
                    break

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
    map_path = Path(os.getenv("TOCHIGI_MAP_PATH", "assets/tochigi_region_distribution.png"))
    if not map_path.exists():
        await interaction.followup.send(
            f"地図ファイルが見つかりません: `{map_path}`\n"
            "READMEの手順に従って添付画像を配置してください。",
            ephemeral=True,
        )
        return

    try:
        map_file = recolor_map(map_path, counts)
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
