import discord
from discord.ext import commands, tasks
import asyncio
import io
import os
from dotenv import load_dotenv

# ===== ENV =====
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

# ===== НАСТРОЙКИ =====
TICKET_CATEGORY_ID = 1449400171380342795
WELCOME_CHANNEL_ID = 1449401482544943156

ADMIN_ROLE_ID = 1449415907045675197
SENIOR_ADMIN_ROLE_ID = 1449447473171927231

# ===== INTENTS =====
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)
bot.remove_command("help")

# ===== СТАТУСЫ =====
STATUSES = [
    discord.Activity(type=discord.ActivityType.watching, name="🟩 Обрабатываем тикеты"),
    discord.Activity(type=discord.ActivityType.watching, name="🟨 Официальный подход"),
    discord.Activity(type=discord.ActivityType.watching, name="🟥 Обрабатываем тикеты"),
]

status_index = 0

@tasks.loop(seconds=10)
async def rotate_status():
    global status_index
    await bot.change_presence(
        status=discord.Status.online,
        activity=STATUSES[status_index]
    )
    status_index = (status_index + 1) % len(STATUSES)

# ===== СЧЁТЧИК =====
ticket_counter = {
    "ЖалобаАДМ": 0,
    "Общие": 0,
    "Квента": 0
}

CATEGORY_NAMES = {
    "ЖалобаАДМ": "жалоба",
    "Общие": "общие",
    "Квента": "квента"
}

# ===== ПРОВЕРКИ =====
def is_staff(member: discord.Member):
    return any(r.id in (ADMIN_ROLE_ID, SENIOR_ADMIN_ROLE_ID) for r in member.roles)

def get_user_ticket(guild: discord.Guild, user: discord.Member):
    category = guild.get_channel(TICKET_CATEGORY_ID)
    if not category:
        return None
    for ch in category.text_channels:
        if ch.topic == f"OWNER:{user.id}":
            return ch
    return None

# ===== ЛОГ =====
async def generate_txt_log(channel: discord.TextChannel):
    lines = []
    async for msg in channel.history(limit=None, oldest_first=True):
        time = msg.created_at.strftime("%d.%m.%Y %H:%M")
        content = msg.content or ""
        if msg.attachments:
            content += " " + " ".join(a.url for a in msg.attachments)
        lines.append(f"[{time}] {msg.author}: {content}")

    buffer = io.BytesIO("\n".join(lines).encode("utf-8"))
    buffer.seek(0)
    return discord.File(buffer, filename=f"{channel.name}.txt")

# ===== EMBED =====
def get_ticket_embed(user: discord.Member, key: str):
    embed = discord.Embed(color=discord.Color.blurple())
    embed.add_field(name="👤 Создатель", value=user.mention, inline=False)

    if key == "ЖалобаАДМ":
        embed.title = "🚨 Жалоба на администрацию"
        embed.add_field(
            name="📋 Форма",
            value="```1. Ник\n2. Должность\n3. Дата\n4. Описание\n5. Доказательства```",
            inline=False
        )
    elif key == "Общие":
        embed.title = "📄 Общий тикет"
        embed.add_field(
            name="📋 Форма",
            value="```Опишите ваш вопрос или проблему```",
            inline=False
        )
    else:
        embed.title = "📝 Подача квенты"
        embed.add_field(
            name="📋 Форма",
            value="```1. Discord\n2. SteamID64\n3. Ссылка```",
            inline=False
        )

    embed.set_footer(text="Для закрытия используйте кнопку ниже")
    return embed

# ===== SELECT =====
class TicketSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(
            placeholder="Выберите категорию тикета",
            options=[
                discord.SelectOption(label="Жалоба на администрацию", value="ЖалобаАДМ", emoji="🚨"),
                discord.SelectOption(label="Общий тикет", value="Общие", emoji="📄"),
                discord.SelectOption(label="Подача квенты", value="Квента", emoji="📝"),
            ]
        )

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await create_ticket(interaction, self.values[0])

class TicketSelectView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(TicketSelect())

# ===== СОЗДАНИЕ =====
async def create_ticket(interaction: discord.Interaction, key: str):
    guild = interaction.guild

    if get_user_ticket(guild, interaction.user):
        return await interaction.followup.send(
            "❌ У вас уже есть открытый тикет",
            ephemeral=True
        )

    category = guild.get_channel(TICKET_CATEGORY_ID)
    ticket_counter[key] += 1

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True)
    }

    admin = guild.get_role(ADMIN_ROLE_ID)
    senior = guild.get_role(SENIOR_ADMIN_ROLE_ID)

    if key == "ЖалобаАДМ":
        overwrites[senior] = discord.PermissionOverwrite(view_channel=True)
        mention = senior.mention
    else:
        overwrites[admin] = discord.PermissionOverwrite(view_channel=True)
        overwrites[senior] = discord.PermissionOverwrite(view_channel=True)
        mention = f"{admin.mention} {senior.mention}"

    channel = await guild.create_text_channel(
        name=f"{CATEGORY_NAMES[key]}-{ticket_counter[key]:03d}",
        category=category,
        overwrites=overwrites,
        topic=f"OWNER:{interaction.user.id}"
    )

    loading = await channel.send(f"{mention}\n⏳ **Тикет загружается...**")
    await asyncio.sleep(5)
    await loading.delete()

    await channel.send(
        embed=get_ticket_embed(interaction.user, key),
        view=CloseTicketView(interaction.user.id)
    )

    await interaction.followup.send(
        f"✅ Тикет создан: {channel.mention}",
        ephemeral=True
    )

# ===== ЗАКРЫТИЕ =====
class CloseTicketView(discord.ui.View):
    def __init__(self, owner_id: int):
        super().__init__(timeout=None)
        self.owner_id = owner_id

    @discord.ui.button(label="🔒 Закрыть тикет", style=discord.ButtonStyle.danger)
    async def close(self, interaction: discord.Interaction, _):
        if interaction.user.id != self.owner_id and not is_staff(interaction.user):
            return await interaction.response.send_message(
                "❌ У вас нет прав",
                ephemeral=True
            )

        try:
            owner = interaction.guild.get_member(self.owner_id)
            await owner.send(
                "📄 **Лог вашего тикета:**",
                file=await generate_txt_log(interaction.channel)
            )
        except:
            pass

        await interaction.channel.delete()

# ===== READY =====
@bot.event
async def on_ready():
    print(f"✅ Бот запущен как {bot.user}")

    if not rotate_status.is_running():
        rotate_status.start()

    channel = bot.get_channel(WELCOME_CHANNEL_ID)
    if channel:
        await channel.send(
            embed=discord.Embed(
                title="🎫 Система тикетов",
                description="Выберите категорию ниже",
                color=discord.Color.green()
            ),
            view=TicketSelectView()
        )

bot.run(TOKEN)
