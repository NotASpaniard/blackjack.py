# -*- coding: utf-8 -*-
"""
Bot Discord Blackjack (cốc cà phê) - Viết hoàn chỉnh theo yêu cầu

Toàn bộ comment bằng tiếng Việt.
Sử dụng discord.py (v2.x) với slash commands và Views/Buttons.

Cách dùng: đặt token vào biến môi trường DISCORD_TOKEN trước khi chạy.
"""
import os
import json
import random
import asyncio
from typing import Dict, Optional, List

import discord
from discord import app_commands
from discord.ext import commands


# --- Cấu hình mặc định ---
# Số cốc mặc định khi user mới
DEFAULT_CUPS = 100
# Tỉ lệ may mắn (tăng cơ hội thắng của người chơi): giá trị thực từ 0.0 đến 1.0
# 0.0 = bình thường, 0.2 = ưu đãi người chơi (ví dụ)
luck_rate = 0.0

# Đường dẫn file lưu balances (đơn giản JSON)
DATA_FILE = os.path.join(os.path.dirname(__file__), 'balances.json')


def load_balances() -> Dict[str, int]:
    """Tải balances từ file JSON, trả về dict user_id->cups"""
    if not os.path.exists(DATA_FILE):
        return {}
    try:
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_balances(balances: Dict[str, int]):
    """Lưu balances vào file JSON"""
    with open(DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(balances, f, ensure_ascii=False, indent=2)


balances = load_balances()


def ensure_user(user: discord.User):
    """Đảm bảo user có entry balances, nếu chưa có thì cấp DEFAULT_CUPS"""
    uid = str(user.id)
    if uid not in balances:
        balances[uid] = DEFAULT_CUPS
        save_balances(balances)


# --- Hỗ trợ Blackjack ---
RANKS = ['A', '2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K']
SUITS = ['♠️', '♥️', '♦️', '♣️']


def draw_card() -> str:
    """Rút 1 lá bài dạng 'A♠️'"""
    return random.choice(RANKS) + random.choice(SUITS)


def card_value(card: str) -> int:
    """Tính giá trị lá bài (A có thể là 1 hoặc 11, đây trả giá trị max=11 dùng khi tính soft)"""
    rank = card[:-2] if card.endswith('\ufe0f') else card[:-1]
    # đối với emoji suit có thể 2 codepoints; để đơn giản xử lý theo prefix
    rank = card[0:-1]
    if rank in ['J', 'Q', 'K']:
        return 10
    if rank == 'A':
        return 11
    try:
        return int(rank)
    except Exception:
        return 0


def hand_value(cards: List[str]) -> int:
    """Tính giá trị tay bài, xử lý A = 1 hoặc 11"""
    vals = [card_value(c) for c in cards]
    total = sum(vals)
    # giảm A từ 11->1 nếu vượt 21
    aces = sum(1 for c in cards if c.startswith('A'))
    while total > 21 and aces > 0:
        total -= 10
        aces -= 1
    return total


def format_hand(cards: List[str]) -> str:
    """Chuẩn hóa hiển thị tay bài"""
    return ' '.join(cards)


# --- Discord Bot setup ---
intents = discord.Intents.default()
bot = commands.Bot(command_prefix='!', intents=intents)


@bot.event
async def on_ready():
    """Sự kiện khi bot sẵn sàng"""
    try:
        synced = await bot.tree.sync()
        print(f"Synced {len(synced)} command(s)")
    except Exception:
        pass
    print(f"Bot ready: {bot.user} (ID {bot.user.id})")


# --- Role helper: đảm bảo role 'Chủ sòng' tồn tại ---
async def ensure_bankrole(guild: discord.Guild) -> discord.Role:
    """Tạo role 'Chủ sòng' nếu chưa có và trả về role đó"""
    role_name = 'Chủ sòng'
    role = discord.utils.get(guild.roles, name=role_name)
    if role is None:
        # tạo role mới
        role = await guild.create_role(name=role_name, reason='Tạo role Chủ sòng cho BJ bot')
    return role


def has_bankrole(member: discord.Member) -> bool:
    """Kiểm tra member có role 'Chủ sòng'"""
    return any(r.name == 'Chủ sòng' for r in member.roles)


def is_admin_or_bank(interaction: discord.Interaction) -> bool:
    """Kiểm tra user là quản trị (manage_guild) hoặc có role Chủ sòng"""
    if interaction.user.guild_permissions.manage_guild:
        return True
    if isinstance(interaction.user, discord.Member) and has_bankrole(interaction.user):
        return True
    return False


# --- View + Buttons cho trò chơi ---
class BJView(discord.ui.View):
    """View chứa nút Đánh và Dừng, quản lý trạng thái ván bài"""

    def __init__(self, player: discord.User, bet: int, ctx_interaction: discord.Interaction):
        super().__init__(timeout=300)
        self.player = player
        self.bet = bet
        self.interaction = ctx_interaction
        # tay bài
        self.p_cards: List[str] = []
        self.b_cards: List[str] = []
        # trạng thái kết thúc
        self.ended = False

    async def on_timeout(self):
        # khi timeout, disable nút
        for child in self.children:
            child.disabled = True
        try:
            await self.interaction.followup.send('Ván bài đã hết thời gian (timeout).', ephemeral=True)
            await self.message.edit(view=self)
        except Exception:
            pass

    async def finish_game(self, result_text: str, embed: discord.Embed):
        """Kết thúc ván: disabled nút, cập nhật số dư, chỉnh message"""
        self.ended = True
        for child in self.children:
            child.disabled = True
        # cập nhật balances
        uid = str(self.player.id)
        ensure_user(self.player)
        # result_text sẽ chứa 'win'/'lose'/'draw' kèm mô tả
        # định dạng: 'WIN:+n' 'LOSE:-n' 'DRAW:0'
        # đơn giản parse
        if result_text.startswith('WIN:'):
            amount = int(result_text.split(':', 1)[1])
            balances[uid] += amount
        elif result_text.startswith('LOSE:'):
            amount = int(result_text.split(':', 1)[1])
            balances[uid] = max(0, balances[uid] - amount)
        elif result_text.startswith('DRAW:'):
            pass
        save_balances(balances)
        # chỉnh message
        try:
            await self.message.edit(embed=embed, view=self)
        except Exception:
            pass

    async def bot_draw_once(self):
        """Bot bốc 1 lá"""
        self.b_cards.append(draw_card())

    async def player_draw_once(self):
        """Người chơi bốc 1 lá"""
        self.p_cards.append(draw_card())

    @discord.ui.button(label='Đánh', style=discord.ButtonStyle.success)
    async def hit(self, interaction: discord.Interaction, button: discord.ui.Button):
        """Xử lý khi người chơi nhấn Đánh"""
        # chỉ cho người chơi khởi tạo thao tác
        if interaction.user.id != self.player.id:
            await interaction.response.send_message('Chỉ người chơi này mới được thao tác ván bài.', ephemeral=True)
            return
        if self.ended:
            await interaction.response.send_message('Ván đã kết thúc.', ephemeral=True)
            return

        # người chơi bốc 1 lá
        await self.player_draw_once()
        # bot bốc 1 lá mỗi lần player bốc (theo yêu cầu)
        await self.bot_draw_once()

        p_val = hand_value(self.p_cards)
        b_val = hand_value(self.b_cards)

        # tạo embed cập nhật
        embed = discord.Embed(title=f'🎲 Blackjack - Ván của {self.player.display_name}', color=discord.Color.blurple())
        embed.add_field(name='👤 Người chơi', value=f'{self.player.mention} ({self.player.display_name})', inline=False)
        embed.add_field(name='💰 Cược', value=f'{self.bet} cốc ☕', inline=False)
        embed.add_field(name='🂡 Bài người chơi', value=f'{format_hand(self.p_cards)}  → {p_val} điểm', inline=False)
        embed.add_field(name='🤖 Bài bot', value=f'{format_hand(self.b_cards)}  → {b_val} điểm', inline=False)

        # kiểm tra kết thúc nếu ai đó bust
        if p_val > 21 and b_val > 21:
            # hòa nếu cả 2 đều quá
            embed.description = '🟨 Kết quả: Hòa! Cả hai đều vượt 21.'
            await interaction.response.send_message('Ván kết thúc — cả hai cùng vượt 21 (hòa).', ephemeral=True)
            # hoàn trả (DRAW)
            await self.finish_game('DRAW:0', embed)
            return
        if p_val > 21:
            embed.description = '🔴 Bạn thua — vượt 21!'
            await interaction.response.send_message('Bạn thua vì vượt 21.', ephemeral=True)
            await self.finish_game(f'LOSE:{self.bet}', embed)
            return
        if b_val > 21:
            embed.description = '🟢 Bạn thắng — bot vượt 21!'
            await interaction.response.send_message('Bạn thắng, bot vượt 21.', ephemeral=True)
            await self.finish_game(f'WIN:{self.bet}', embed)
            return

        # nếu chưa kết thúc, cập nhật message
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label='Dừng', style=discord.ButtonStyle.danger)
    async def stand(self, interaction: discord.Interaction, button: discord.ui.Button):
        """Xử lý khi người chơi nhấn Dừng"""
        if interaction.user.id != self.player.id:
            await interaction.response.send_message('Chỉ người chơi này mới được thao tác ván bài.', ephemeral=True)
            return
        if self.ended:
            await interaction.response.send_message('Ván đã kết thúc.', ephemeral=True)
            return

        # bot sẽ bốc đến >=17 hoặc quá 21
        while hand_value(self.b_cards) < 17:
            await self.bot_draw_once()

        p_val = hand_value(self.p_cards)
        b_val = hand_value(self.b_cards)

        embed = discord.Embed(title=f'🎲 Blackjack - Kết quả ván {self.player.display_name}', color=discord.Color.green())
        embed.add_field(name='👤 Người chơi', value=f'{self.player.mention} ({self.player.display_name})', inline=False)
        embed.add_field(name='💰 Cược', value=f'{self.bet} cốc ☕', inline=False)
        embed.add_field(name='🂡 Bài người chơi', value=f'{format_hand(self.p_cards)}  → {p_val} điểm', inline=False)
        embed.add_field(name='🤖 Bài bot', value=f'{format_hand(self.b_cards)}  → {b_val} điểm', inline=False)

        # so kết quả
        if p_val > 21 and b_val > 21:
            embed.description = '🟨 Hòa — cả hai đều vượt 21.'
            await interaction.response.send_message('Hòa — cả hai đều vượt 21.', ephemeral=True)
            await self.finish_game('DRAW:0', embed)
            return
        if p_val > 21:
            embed.description = '🔴 Bạn thua — vượt 21!'
            await interaction.response.send_message('Bạn thua vì vượt 21.', ephemeral=True)
            await self.finish_game(f'LOSE:{self.bet}', embed)
            return
        if b_val > 21:
            embed.description = '🟢 Bạn thắng — bot vượt 21!'
            await interaction.response.send_message('Bạn thắng, bot vượt 21.', ephemeral=True)
            await self.finish_game(f'WIN:{self.bet}', embed)
            return

        # bình thường so điểm
        if p_val > b_val:
            embed.description = f'🟢 Bạn thắng! ({p_val} > {b_val})'
            await interaction.response.send_message('Bạn thắng — điểm cao hơn bot!', ephemeral=True)
            await self.finish_game(f'WIN:{self.bet}', embed)
            return
        if p_val < b_val:
            embed.description = f'🔴 Bạn thua! ({p_val} < {b_val})'
            await interaction.response.send_message('Bạn thua — bot có điểm cao hơn.', ephemeral=True)
            await self.finish_game(f'LOSE:{self.bet}', embed)
            return

        # hòa điểm
        embed.description = f'🟨 Hòa — cùng {p_val} điểm.'
        await interaction.response.send_message('Hòa — cùng điểm.', ephemeral=True)
        await self.finish_game('DRAW:0', embed)


# --- Slash command: /bj (chơi) ---
@bot.tree.command(name='bj', description='Bắt đầu ván Blackjack bằng cốc cà phê')
@app_commands.describe(bet='Số cốc cà phê để cược')
async def bj(interaction: discord.Interaction, bet: int):
    """Lệnh khởi bắt ván Blackjack. Người chơi nhận 2 lá, bot 2 lá, hiển thị view."""
    await interaction.response.defer()
    user = interaction.user
    ensure_user(user)
    uid = str(user.id)

    # kiểm tra bet hợp lệ
    if bet <= 0:
        await interaction.followup.send('Số cốc cược phải lớn hơn 0.', ephemeral=True)
        return
    if balances.get(uid, 0) < bet:
        await interaction.followup.send(f'Bạn không có đủ cốc. Số dư hiện tại: {balances.get(uid,0)} cốc.', ephemeral=True)
        return

    # tạo view và chia bài
    view = BJView(player=user, bet=bet, ctx_interaction=interaction)
    # chia 2 lá cho mỗi bên
    view.p_cards = [draw_card(), draw_card()]
    view.b_cards = [draw_card(), draw_card()]

    # áp dụng luck_rate: nếu có may mắn, có tỉ lệ đổi 1 lá bot thành lá nhỏ hơn (giúp player)
    if luck_rate > 0 and random.random() < luck_rate:
        # nếu bot có lá lớn (10,J,Q,K) đổi thành 2..6 nhỏ để ưu đãi player
        for i, c in enumerate(view.b_cards):
            if c[0] in ['1','J','Q','K'] or c[0] == '1':
                # thay thế bằng lá nhỏ
                view.b_cards[i] = random.choice(['2','3','4','5','6']) + random.choice(SUITS)
                break

    p_val = hand_value(view.p_cards)
    b_val = hand_value(view.b_cards)

    # tạo embed ban đầu
    embed = discord.Embed(title='🎲 Blackjack - Bắt đầu ván', color=discord.Color.gold())
    embed.add_field(name='👤 Người chơi', value=f'{user.mention} ({user.display_name})', inline=False)
    embed.add_field(name='💰 Cược', value=f'{bet} cốc ☕', inline=False)
    embed.add_field(name='🂡 Bài người chơi', value=f'{format_hand(view.p_cards)}  → {p_val} điểm', inline=False)
    embed.add_field(name='🤖 Bài bot', value=f'{view.b_cards[0]} ❓ (1 lá úp)', inline=False)
    embed.set_footer(text='Nhấn Đánh để bốc thêm hoặc Dừng để chốt. Tối đa 300s không hoạt động sẽ huỷ.')

    # gửi message và lưu object message trong view
    msg = await interaction.followup.send(embed=embed, view=view)
    view.message = await msg.original_response()


# --- Quản lý: give, set, chattay ---
@bot.tree.command(name='bj_give', description='Chuyển cốc cà phê cho người khác (Chủ sòng mới dùng được)')
@app_commands.describe(user='Người nhận', cups='Số cốc chuyển')
async def bj_give(interaction: discord.Interaction, user: discord.Member, cups: int):
    await interaction.response.defer(ephemeral=True)
    # kiểm tra role
    if not is_admin_or_bank(interaction):
        await interaction.followup.send('Bạn không có quyền dùng lệnh này. (Cần là Quản trị hoặc Chủ sòng)')
        return
    if cups <= 0:
        await interaction.followup.send('Số cốc phải > 0.', ephemeral=True)
        return
    ensure_user(user)
    balances[str(user.id)] = balances.get(str(user.id), 0) + cups
    save_balances(balances)
    await interaction.followup.send(f'Đã chuyển {cups} cốc cho {user.mention}. Số dư mới: {balances[str(user.id)]} cốc.', ephemeral=True)


@bot.tree.command(name='bj_set', description='Gán role Chủ sòng cho 1 user (admin/Chủ sòng)')
@app_commands.describe(user='Người được gán')
async def bj_set(interaction: discord.Interaction, user: discord.Member):
    await interaction.response.defer(ephemeral=True)
    if not is_admin_or_bank(interaction):
        await interaction.followup.send('Bạn không có quyền gán Chủ sòng.', ephemeral=True)
        return
    guild = interaction.guild
    if guild is None:
        await interaction.followup.send('Lệnh chỉ dùng trong server (guild).', ephemeral=True)
        return
    role = await ensure_bankrole(guild)
    await user.add_roles(role, reason=f'Gán Chủ sòng bởi {interaction.user}')
    await interaction.followup.send(f'Đã gán role Chủ sòng cho {user.mention}.', ephemeral=True)


@bot.tree.command(name='bj_chattay', description='Gỡ role Chủ sòng khỏi user (admin/Chủ sòng)')
@app_commands.describe(user='Người bị gỡ')
async def bj_chattay(interaction: discord.Interaction, user: discord.Member):
    await interaction.response.defer(ephemeral=True)
    if not is_admin_or_bank(interaction):
        await interaction.followup.send('Bạn không có quyền gỡ Chủ sòng.', ephemeral=True)
        return
    guild = interaction.guild
    if guild is None:
        await interaction.followup.send('Lệnh chỉ dùng trong server (guild).', ephemeral=True)
        return
    role = discord.utils.get(guild.roles, name='Chủ sòng')
    if role is None:
        await interaction.followup.send('Chưa có role Chủ sòng trên server này.', ephemeral=True)
        return
    await user.remove_roles(role, reason=f'Gỡ Chủ sòng bởi {interaction.user}')
    await interaction.followup.send(f'Đã gỡ role Chủ sòng khỏi {user.mention}.', ephemeral=True)


# --- Lệnh phụ: xem số dư, lấy 100 cốc lần đầu ---
@bot.tree.command(name='bj_balance', description='Xem số dư cốc cà phê của bạn')
async def bj_balance(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    ensure_user(interaction.user)
    await interaction.followup.send(f'Số dư của bạn: {balances.get(str(interaction.user.id),0)} cốc ☕', ephemeral=True)


@bot.tree.command(name='bj_claim', description='Nhận 100 cốc lần đầu (nếu chưa có)')
async def bj_claim(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    uid = str(interaction.user.id)
    if uid in balances:
        await interaction.followup.send('Bạn đã có số dư trước đó, không thể nhận thêm qua lệnh này.', ephemeral=True)
        return
    balances[uid] = DEFAULT_CUPS
    save_balances(balances)
    await interaction.followup.send(f'Đã cấp {DEFAULT_CUPS} cốc cho bạn. Chúc chơi vui!', ephemeral=True)


# --- Khởi động ---
def main():
    token = os.environ.get('DISCORD_TOKEN')
    if not token:
        print('Vui lòng đặt biến môi trường DISCORD_TOKEN rồi chạy bot.')
        return
    bot.run(token)


if __name__ == '__main__':
    main()

