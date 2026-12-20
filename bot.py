import io
import os
from collections import Counter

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


TOCHIGI_OUTLINE = [
    (265, 55), (300, 38), (330, 48), (360, 38), (390, 58),
    (430, 58), (470, 78), (510, 98), (530, 128), (550, 170),
    (550, 220), (565, 260), (555, 300), (575, 340), (590, 380),
    (575, 430), (560, 480), (550, 520), (530, 560), (500, 600),
    (460, 625), (420, 650), (370, 665), (330, 635), (280, 620),
    (240, 600), (210, 565), (180, 530), (150, 500), (160, 450),
    (135, 410), (120, 370), (105, 330), (115, 290), (100, 250),
    (115, 220), (120, 180), (145, 145), (175, 115), (205, 85),
    (235, 65),
]

REGION_POLYGONS = {
    "那須エリア": [(80, 35), (540, 35), (560, 240), (470, 290), (380, 270), (300, 310), (250, 280), (150, 300), (90, 250)],
    "県央エリア": [(90, 250), (250, 280), (380, 270), (420, 370), (330, 460), (220, 430), (100, 390)],
    "県東エリア": [(380, 270), (560, 240), (580, 430), (460, 500), (330, 460), (420, 370)],
    "日光エリア": [(80, 150), (250, 280), (300, 310), (330, 460), (220, 430), (100, 390), (90, 250)],
    "県南エリア": [(100, 390), (330, 460), (460, 500), (580, 430), (570, 650), (380, 690), (200, 620), (90, 520)],
}

REGION_LABELS = {
    "那須エリア": ("Nasu", 350, 175),
    "県央エリア": ("Ken-ou", 235, 365),
    "県東エリア": ("Ken-toh", 455, 385),
    "日光エリア": ("Nikko", 175, 470),
    "県南エリア": ("Ken-nan", 350, 575),
}


def create_region_map(counts: dict[str, int]) -> io.BytesIO:
    width, height = 640, 720
    image = Image.new("RGB", (width, height), (248, 250, 252))
    province_mask = Image.new("1", (width, height), 0)
    province_draw = ImageDraw.Draw(province_mask)
    province_draw.polygon(TOCHIGI_OUTLINE, fill=1)

    region_masks = {}
    for region, polygon in REGION_POLYGONS.items():
        mask = Image.new("1", (width, height), 0)
        ImageDraw.Draw(mask).polygon(polygon, fill=1)
        region_masks[region] = mask

    maximum = max(counts.values(), default=0)
    region_colors = {
        region: heat_color(counts.get(region, 0), maximum)
        for region in REGION_ROLE_NAMES
    }
    provinces = province_mask.load()
    assignment = {}

    for y in range(height):
        for x in range(width):
            if not provinces[x, y]:
                continue
            containing = [
                region for region in REGION_ROLE_NAMES
                if region_masks[region].getpixel((x, y))
            ]
            if containing:
                assignment[x, y] = containing[0]
                continue

            nearest_region = min(
                REGION_LABELS,
                key=lambda region: (x - REGION_LABELS[region][1]) ** 2
                + (y - REGION_LABELS[region][2]) ** 2,
            )
            assignment[x, y] = nearest_region

    pixels = image.load()
    for (x, y), region in assignment.items():
        pixels[x, y] = region_colors[region]

    draw = ImageDraw.Draw(image)
    for (x, y), region in assignment.items():
        for dx, dy in ((1, 0), (0, 1)):
            neighbor = assignment.get((x + dx, y + dy))
            if neighbor is not None and neighbor != region:
                draw.point((x, y), fill=(255, 255, 255))

    draw.line(TOCHIGI_OUTLINE + [TOCHIGI_OUTLINE[0]], fill=(80, 80, 80), width=4)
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

    for region, (label, x, y) in REGION_LABELS.items():
        draw.text((x + 1, y + 1), label, font=font, fill=(60, 60, 60), anchor="mm")
        draw.text((x, y), label, font=font, fill=(255, 255, 255), anchor="mm")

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
