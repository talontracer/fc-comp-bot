import os
import discord
from discord.ext import commands
from discord import app_commands
import sqlite3
import datetime
import random
import string

TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)

# Database setup
conn = sqlite3.connect("compbot.db")
cursor = conn.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    squad_id TEXT,
    channel_id INTEGER,
    wins INTEGER,
    losses INTEGER,
    active INTEGER
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS players (
    session_id INTEGER,
    user_id INTEGER,
    username TEXT
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS matches (
    session_id INTEGER,
    result TEXT,
    map TEXT,
    score TEXT,
    timestamp TEXT
)
""")

conn.commit()

# Add role column to existing players table if it doesn't already exist
cursor.execute("PRAGMA table_info(players)")
player_columns = [column[1] for column in cursor.fetchall()]
if "role" not in player_columns:
    cursor.execute("ALTER TABLE players ADD COLUMN role TEXT")
    conn.commit()


def generate_id():
    return "S" + "".join(random.choices(string.digits, k=3))


def wl_ratio(w, l):
    if w == 0 and l == 0:
        return "N/A"
    if l == 0:
        return "Perfect"
    return f"{round(w / l, 2):.2f}"


def format_player_lines(players):
    # players should be a list of tuples like: (role, username)
    ordered_roles = [
        "Tank 1",
        "Tank 2",
        "DPS 1",
        "DPS 2",
        "Support 1",
        "Support 2"
    ]

    role_order = {role: index for index, role in enumerate(ordered_roles)}

    cleaned_players = []
    for role, username in players:
        safe_role = role if role else "Unknown"
        safe_username = username if username else "Unknown"
        cleaned_players.append((safe_role, safe_username))

    cleaned_players.sort(key=lambda x: role_order.get(x[0], 999))

    return "\n".join([f"{role} — {username}" for role, username in cleaned_players])


@bot.event
async def on_ready():
    await bot.change_presence(
        status=discord.Status.online,
        activity=discord.Game(name="tracking comp squads")
    )
    await bot.tree.sync()
    print(f"Bot connected as {bot.user}")


@bot.tree.command(name="squad_start", description="Start a new comp squad session")
@app_commands.describe(
    tank1="Tank 1 name (optional)",
    tank2="Tank 2 name (optional)",
    dps1="DPS 1 name (optional)",
    dps2="DPS 2 name (optional)",
    support1="Support 1 name (optional)",
    support2="Support 2 name (optional)"
)
async def squad_start(
    interaction: discord.Interaction,
    tank1: str = None,
    tank2: str = None,
    dps1: str = None,
    dps2: str = None,
    support1: str = None,
    support2: str = None
):
    role_entries = [
        ("Tank 1", tank1),
        ("Tank 2", tank2),
        ("DPS 1", dps1),
        ("DPS 2", dps2),
        ("Support 1", support1),
        ("Support 2", support2)
    ]

    member_list = []
    for role, player_name in role_entries:
        if player_name and player_name.strip():
            member_list.append((role, player_name.strip()))

    if len(member_list) < 2 or len(member_list) > 6:
        await interaction.response.send_message(
            "A squad must have between 2 and 6 players.",
            ephemeral=True
        )
        return

    squad_id = generate_id()

    # make sure the ID is unique among active squads
    while True:
        cursor.execute("SELECT 1 FROM sessions WHERE squad_id=? AND active=1", (squad_id,))
        existing = cursor.fetchone()
        if not existing:
            break
        squad_id = generate_id()

    cursor.execute(
        "INSERT INTO sessions (squad_id, channel_id, wins, losses, active) VALUES (?, ?, 0, 0, 1)",
        (squad_id, interaction.channel.id)
    )
    session_id = cursor.lastrowid

    for role, username in member_list:
        cursor.execute(
            "INSERT INTO players (session_id, user_id, username, role) VALUES (?, ?, ?, ?)",
            (session_id, 0, username, role)
        )

    conn.commit()

    embed = discord.Embed(title=f"Squad Created — {squad_id}", color=0x00FF99)
    embed.add_field(name="Players", value=format_player_lines(member_list), inline=False)
    embed.add_field(
        name="Record",
        value="Wins: 0\nLosses: 0\nW/L Ratio: N/A",
        inline=False
    )

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="squad_win", description="Log a win")
@app_commands.describe(
    squad_id="The squad ID, like S123",
    map="Map name (optional)",
    score="Score (optional)"
)
async def squad_win(
    interaction: discord.Interaction,
    squad_id: str,
    map: str = None,
    score: str = None
):
    cursor.execute(
        "SELECT id, wins, losses FROM sessions WHERE squad_id=? AND active=1",
        (squad_id,)
    )
    session = cursor.fetchone()

    if not session:
        await interaction.response.send_message("Squad not found.", ephemeral=True)
        return

    session_id, wins, losses = session
    wins += 1

    cursor.execute("UPDATE sessions SET wins=? WHERE id=?", (wins, session_id))
    cursor.execute(
        "INSERT INTO matches VALUES (?, ?, ?, ?, ?)",
        (session_id, "WIN", map, score, str(datetime.datetime.now()))
    )
    conn.commit()

    ratio = wl_ratio(wins, losses)

    cursor.execute(
        "SELECT role, username FROM players WHERE session_id=?",
        (session_id,)
    )
    players = cursor.fetchall()
    player_list = format_player_lines(players)

    embed = discord.Embed(title=f"Win Logged — {squad_id}", color=0x00FF99)
    embed.add_field(name="Players", value=player_list, inline=False)
    embed.add_field(
        name="Record",
        value=f"Wins: {wins}\nLosses: {losses}\nW/L Ratio: {ratio}",
        inline=False
    )

    if map or score:
        embed.add_field(
            name="Match Info",
            value=f"Map: {map or 'N/A'}\nScore: {score or 'N/A'}",
            inline=False
        )

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="squad_loss", description="Log a loss")
@app_commands.describe(
    squad_id="The squad ID, like S123",
    map="Map name (optional)",
    score="Score (optional)"
)
async def squad_loss(
    interaction: discord.Interaction,
    squad_id: str,
    map: str = None,
    score: str = None
):
    cursor.execute(
        "SELECT id, wins, losses FROM sessions WHERE squad_id=? AND active=1",
        (squad_id,)
    )
    session = cursor.fetchone()

    if not session:
        await interaction.response.send_message("Squad not found.", ephemeral=True)
        return

    session_id, wins, losses = session
    losses += 1

    cursor.execute("UPDATE sessions SET losses=? WHERE id=?", (losses, session_id))
    cursor.execute(
        "INSERT INTO matches VALUES (?, ?, ?, ?, ?)",
        (session_id, "LOSS", map, score, str(datetime.datetime.now()))
    )
    conn.commit()

    ratio = wl_ratio(wins, losses)

    cursor.execute(
        "SELECT role, username FROM players WHERE session_id=?",
        (session_id,)
    )
    players = cursor.fetchall()
    player_list = format_player_lines(players)

    embed = discord.Embed(title=f"Loss Logged — {squad_id}", color=0xFF4D4D)
    embed.add_field(name="Players", value=player_list, inline=False)
    embed.add_field(
        name="Record",
        value=f"Wins: {wins}\nLosses: {losses}\nW/L Ratio: {ratio}",
        inline=False
    )

    if map or score:
        embed.add_field(
            name="Match Info",
            value=f"Map: {map or 'N/A'}\nScore: {score or 'N/A'}",
            inline=False
        )

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="squad_record", description="Show squad record")
@app_commands.describe(squad_id="The squad ID, like S123")
async def squad_record(interaction: discord.Interaction, squad_id: str):
    cursor.execute("SELECT id, wins, losses FROM sessions WHERE squad_id=?", (squad_id,))
    session = cursor.fetchone()

    if not session:
        await interaction.response.send_message("Squad not found.", ephemeral=True)
        return

    session_id, wins, losses = session
    ratio = wl_ratio(wins, losses)

    cursor.execute(
        "SELECT role, username FROM players WHERE session_id=?",
        (session_id,)
    )
    players = cursor.fetchall()

    cursor.execute(
        "SELECT result, map, score FROM matches WHERE session_id=?",
        (session_id,)
    )
    matches = cursor.fetchall()

    player_list = format_player_lines(players)

    history = "\n".join([
        f"{m[0]} — {m[1] or 'Unknown Map'} — {m[2] or 'No Score'}"
        for m in matches
    ]) if matches else "None yet"

    embed = discord.Embed(title=f"Squad Record — {squad_id}", color=0x3498DB)
    embed.add_field(name="Players", value=player_list, inline=False)
    embed.add_field(
        name="Record",
        value=f"Wins: {wins}\nLosses: {losses}\nW/L Ratio: {ratio}",
        inline=False
    )
    embed.add_field(name="Match History", value=history, inline=False)

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="active_squads", description="List active squads")
async def active_squads(interaction: discord.Interaction):
    cursor.execute("SELECT id, squad_id, wins, losses FROM sessions WHERE active=1")
    squads = cursor.fetchall()

    if not squads:
        await interaction.response.send_message("No active squads.")
        return

    embed = discord.Embed(title="Active Squads", color=0x5865F2)

    for session_id, squad_id, wins, losses in squads:
        cursor.execute(
            "SELECT role, username FROM players WHERE session_id=?",
            (session_id,)
        )
        players = cursor.fetchall()

        ratio = wl_ratio(wins, losses)
        player_text = format_player_lines(players)

        value = (
            f"{player_text}\n\n"
            f"Record: {wins}W / {losses}L\n"
            f"W/L Ratio: {ratio}"
        )

        embed.add_field(name=squad_id, value=value, inline=False)

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="squad_end", description="End a squad session")
@app_commands.describe(squad_id="The squad ID, like S123")
async def squad_end(interaction: discord.Interaction, squad_id: str):
    cursor.execute("UPDATE sessions SET active=0 WHERE squad_id=?", (squad_id,))
    conn.commit()

    await interaction.response.send_message(f"Squad {squad_id} session closed.")


bot.run(TOKEN)