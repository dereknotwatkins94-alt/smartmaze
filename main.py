"""Умный Лабиринт. Запуск: python main.py (Python 3.9+)."""
import math
import os
import random
import sys
from pathlib import Path

os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')
try:
    import pygame
except ImportError:
    raise SystemExit('Установите pygame: python -m pip install -r requirements.txt')
from core import ITEM_FIELDS, CustomLevels, HighScores, Maze

BG = (19, 21, 24)
PANEL = (28, 31, 35)
WALL = (49, 53, 58)
WHITE = (236, 237, 232)
MUTED = (143, 151, 151)
BLUE = (150, 201, 191)
RED = (233, 114, 105)
PURPLE = (192, 110, 255)
GOLD = (214, 193, 130)
GREEN = (149, 192, 149)
CYAN = (145, 191, 210)
YELLOW = (248, 218, 91)


class Player:
    """Логическая клетка и интерполяция между соседними клетками."""

    def __init__(self, cell):
        self.cell = self.origin = self.target = cell
        self.progress = 1.0
        self.hp = 3
        self.invincible = 0.0
        self.boost = 0.0
        self.distance = 0
        self.shield = 0.0
        self.sword = 0.0

    @property
    def position(self):
        return (self.origin[0] + (self.target[0] - self.origin[0]) * self.progress,
                self.origin[1] + (self.target[1] - self.origin[1]) * self.progress)

    def move(self, destination):
        self.origin, self.target, self.progress = self.cell, destination, 0.0

    def update(self, dt, maze, direction):
        self.invincible = max(0, self.invincible - dt)
        self.boost = max(0, self.boost - dt)
        self.shield = max(0, self.shield - dt)
        self.sword = max(0, self.sword - dt)
        if self.progress < 1:
            self.progress = min(1, self.progress + dt * (6.8 if self.boost else 4.8))
            if self.progress == 1:
                self.cell = self.target
                self.distance += 1
        if self.progress == 1 and direction != (0, 0):
            destination = (self.cell[0] + direction[0], self.cell[1] + direction[1])
            if maze.walkable(destination):
                self.move(destination)


class Enemy(Player):
    """Враг выбирает маршрут после каждого шага по лабиринту."""

    WANDER_SIGHT_DISTANCE = 5

    def __init__(self, cell, speed, *, predictive=False, pursuer=None, lookahead=0, wander_rng=None):
        super().__init__(cell)
        self.speed = speed
        self.predictive = predictive
        self.pursuer = pursuer
        self.lookahead = 2 if predictive else lookahead
        self.wander_rng = wander_rng
        self.route = []

    @property
    def color(self):
        if self.wander_rng is not None:
            return YELLOW
        if self.predictive:
            return PURPLE
        return GREEN if self.lookahead else RED

    def effective_speed(self, slowed, survival=False):
        # Вспышка быстрее даже усиленного игрока: защититься помогут щит и меч.
        if survival:
            return max(7.5, self.speed)
        return self.speed * (0.42 if slowed else 1)

    def chase(self, dt, maze, goal, slowed, survival=False):
        if self.progress < 1:
            self.progress = min(1, self.progress + dt * self.effective_speed(slowed, survival))
            if self.progress == 1:
                self.cell = self.target
        if self.progress == 1:
            if self.wander_rng is None or maze.visible_in_corridor(self.cell, goal, self.WANDER_SIGHT_DISTANCE):
                self.route = maze.astar(self.cell, goal)
            else:
                neighbors = maze.neighbors(self.cell)
                self.route = [self.cell, self.wander_rng.choice(neighbors)] if neighbors else []
            if len(self.route) > 1:
                self.move(self.route[1])


class UI:
    """Единая отрисовка текста, кнопок и панелей; шрифт с кириллицей."""

    def __init__(self, screen):
        self.screen = screen
        font_path = pygame.font.match_font('dejavusans,arial,liberationsans')
        self.fonts = {n: pygame.font.Font(font_path, n) for n in (16, 18, 22, 28, 44, 64, 112)}
        self.buttons = []

    def text(self, text, x, y, size=22, color=WHITE, center=False):
        surface = self.fonts[size].render(str(text), True, color)
        rect = surface.get_rect(center=(x, y)) if center else surface.get_rect(topleft=(x, y))
        self.screen.blit(surface, rect)

    def button(self, label, rect, action):
        rect = pygame.Rect(rect)
        mx, my = pygame.mouse.get_pos()
        window = pygame.display.get_surface()
        mouse = (mx * self.screen.get_width() / window.get_width(),
                 my * self.screen.get_height() / window.get_height())
        hover = rect.collidepoint(mouse)
        pygame.draw.rect(self.screen, (40, 46, 48) if hover else PANEL, rect, border_radius=5)
        if hover:
            pygame.draw.rect(self.screen, BLUE, (rect.x, rect.y + 12, 2, rect.height - 24))
        self.text(label, *rect.center, center=True)
        self.buttons.append((rect, action))


class Game:
    WIDTH, HEIGHT = 1120, 850
    LEVELS = ((15, 15, 4, 1.5), (17, 17, 5, 1.7), (21, 21, 6, 1.9),
              (21, 21, 6, 2.0), (25, 23, 7, 2.2), (27, 27, 8, 2.4),
              (31, 29, 9, 2.6), (35, 31, 10, 2.8))
    MAX_ENEMIES = 48
    SPAWN_INTERVAL = 5.0
    SURVIVAL_INTERVAL = 10.0
    SURVIVAL_DURATION = 3.0
    MAP_FIELDS = ('maze', *ITEM_FIELDS, 'enemies', 'portal')
    EDITOR_TOOLS = (('wall', 'Стена'), ('floor', 'Проход'), ('erase', 'Убрать предмет'),
                    ('keys', 'Ключ'), ('coins', 'Монета'), ('medkits', 'Аптечка'),
                    ('energy', 'Энергетик'), ('shields', 'Щит'), ('swords', 'Меч'))

    def __init__(self, scores_path=None):
        pygame.init()
        desktop = pygame.display.Info()
        scale = min(1.0, max(0.3, (desktop.current_w - 80) / self.WIDTH),
                    max(0.3, (desktop.current_h - 100) / self.HEIGHT))
        self.window = pygame.display.set_mode((int(self.WIDTH * scale), int(self.HEIGHT * scale)))
        # Логическая поверхность масштабируется целиком: HUD виден даже на 1366x768.
        self.screen = pygame.Surface((self.WIDTH, self.HEIGHT))
        pygame.display.set_caption('Умный Лабиринт • Smart Maze')
        self.clock = pygame.time.Clock()
        self.ui = UI(self.screen)
        # В собранном приложении данные пишутся в профиль, а не во временную
        # директорию PyInstaller. На Windows путь не зависит от прав к папке exe.
        if scores_path is None:
            if sys.platform == 'win32':
                data_dir = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'SmartMaze'
            else:
                data_dir = Path.home() / 'Library' / 'Application Support' / 'SmartMaze'
            scores_path = data_dir / 'high_scores.json'
        self.scores = HighScores(scores_path)
        self.catalog = CustomLevels(Path(scores_path).with_name('custom_levels.json'))
        self.catalog_page = 0
        self.notice = ''
        self.pending_seed = None
        self.state = 'menu'
        self.show_enemy_paths = False
        self.running = True
        self.fields = ['21', '21', '3']
        self.active_field = 0
        self.error = ''
        self.editor_settings = None
        self.rng = random.Random()
        self.anim = 0.0

    def start(self, custom=False, level=0, *, layout=None):
        if level is not None and (type(level) is not int or not 0 <= level < len(self.LEVELS)):
            raise ValueError('Уровень должен быть от 1 до 8.')
        if level is None and custom:
            raise ValueError('Уровень «Тест» запускается отдельно от кастомного режима.')
        self.custom = custom
        self.notice = ''
        self.start_level = level
        if custom:
            try:
                w, h, density = map(int, self.fields)
                if not (9 <= w <= 51 and 9 <= h <= 35 and w % 2 and h % 2 and 0 <= density <= 10):
                    raise ValueError
                self.custom_settings = (w, h, density)
            except ValueError:
                self.error = 'Нечетные размеры: 9–51 × 9–35. Плотность: 0–10.'
                return False
        self.custom_layout = layout
        self.seed = self.pending_seed if self.pending_seed is not None else random.SystemRandom().randrange(2**63)
        self.pending_seed = None
        self.rng = random.Random(self.seed)
        self.score, self.level, self.total_distance = 0, level, 0
        self.load_level()
        return True

    @property
    def is_campaign(self):
        return not self.custom and self.level is not None

    def load_level(self):
        self.level_elapsed = 0.0
        self.spawn_elapsed = 0.0
        if self.custom:
            w, h, density = self.custom_settings
            count, speed = None, 1.9
        else:
            w, h, count, speed = self.LEVELS[self.level] if self.is_campaign else (21, 21, 6, 1.9)
        self.maps = []
        self.map_index = 0
        self.portal_cooldown = 0.0
        map_count = 2 if self.is_campaign and self.level >= 3 else 1
        for _ in range(map_count):
            layout = self.custom_layout if self.custom else None
            maze = (Maze(w, h, grid=layout['grid'], exit_cell=tuple(layout['exit']))
                    if layout else Maze(w, h, self.rng))
            # Портал занимает клетку внешней стены с проходом внутрь.
            portal = (0, 1) if map_count == 2 else None
            if portal:
                maze.grid[1][0] = 0
                maze.passages.append(portal)
            available = [p for p in maze.passages if p not in (maze.start, maze.exit, portal)]
            self.rng.shuffle(available)
            def take(number):
                result = set(available[:number])
                del available[:number]
                return result
            board = dict(maze=maze, portal=portal)
            if layout:
                board.update({name: {tuple(cell) for cell in layout['items'][name]} for name in ITEM_FIELDS})
                occupied = {cell for name in ITEM_FIELDS for cell in board[name]}
                available = [cell for cell in available if cell not in occupied]
            else:
                board['keys'] = take(3)
                board['coins'] = take(max(10, len(maze.passages) // 9))
                board['medkits'] = take(max(5, len(maze.passages) // 35))
                board['energy'] = take(max(3, len(maze.passages) // 70))
                board['shields'] = take(max(2, len(maze.passages) // 100))
                board['swords'] = take(max(2, len(maze.passages) // 120))
            spawns = [p for p in available if maze.distances.get(p, 0) >= 8]
            enemy_count = min(20, round(len(maze.passages) * density / 100)) if self.custom else count
            positions = self.rng.sample(spawns, min(enemy_count, len(spawns)))
            extra_enemies = []
            if not self.custom:
                *positions, green, yellow = positions
                extra_enemies = [
                    Enemy(green, speed, lookahead=5),
                    Enemy(yellow, speed, wander_rng=random.Random(self.rng.getrandbits(64))),
                ]
            if self.level is None:
                pursuers = [Enemy(cell, speed) for cell in positions[:2]]
                board['enemies'] = pursuers + [
                    Enemy(cell, speed, predictive=True, pursuer=pursuer)
                    for cell, pursuer in zip(positions[2:], pursuers)
                ]
            else:
                predictive_count = round(len(positions) / 3)
                board['enemies'] = [Enemy(cell, speed, predictive=index < predictive_count)
                                    for index, cell in enumerate(positions)]
            board['enemies'].extend(extra_enemies)
            self.maps.append(board)
        self.player = Player(self.maps[0]['maze'].start)
        self.select_map(0)
        self.required_keys = 3 * map_count
        self.time_left = max(120, sum(len(m['maze'].passages) for m in self.maps) * .8)
        self.state = 'playing'
        self.cell_size = min(34, (self.WIDTH - 64) // w, (self.HEIGHT - 210) // h)
        self.offset = ((self.WIDTH - self.cell_size * w) // 2, 155)

    @property
    def survival_active(self):
        return (self.is_campaign and self.level >= 4
                and self.level_elapsed >= self.SURVIVAL_INTERVAL
                and self.level_elapsed % self.SURVIVAL_INTERVAL < self.SURVIVAL_DURATION)

    def update_hazards(self, dt):
        """Единые часы уровня: пауза их останавливает, портал не обнуляет."""
        self.level_elapsed += dt
        if self.is_campaign and self.level >= 3:
            self.spawn_elapsed += dt
            while self.spawn_elapsed >= self.SPAWN_INTERVAL - 1e-9:
                self.spawn_elapsed = max(0.0, self.spawn_elapsed - self.SPAWN_INTERVAL)
                self.spawn_enemy()

    def spawn_enemy(self):
        """Спавн на активной карте, вдали от игрока, предметов и порталов."""
        if not self.is_campaign or len(self.enemies) >= self.MAX_ENEMIES:
            return False
        distances = {self.player.cell: 0}
        queue = [self.player.cell]
        for cell in queue:
            for neighbor in self.maze.neighbors(cell):
                if neighbor not in distances:
                    distances[neighbor] = distances[cell] + 1
                    queue.append(neighbor)
        occupied = self.keys | self.coins | self.medkits | self.energy | self.shields | self.swords
        occupied |= {self.maze.start, self.maze.exit, self.portal, self.player.cell, self.player.target}
        for enemy in self.enemies:
            occupied.update((enemy.cell, enemy.target))
        candidates = [cell for cell in self.maze.passages if cell not in occupied
                      and distances.get(cell, 0) >= 8
                      and abs(cell[0] - self.player.target[0]) + abs(cell[1] - self.player.target[1]) >= 3
                      and abs(cell[0] - 1) + abs(cell[1] - 1) >= 3]
        if not candidates:
            return False
        speed = self.LEVELS[self.level][3]
        color = self.rng.choice((RED, PURPLE, YELLOW, GREEN))
        cell = self.rng.choice(candidates)
        wander_rng = random.Random(self.rng.getrandbits(64)) if color == YELLOW else None
        self.enemies.append(Enemy(cell, speed, predictive=color == PURPLE,
                                  lookahead=5 if color == GREEN else 0, wander_rng=wander_rng))
        return True

    def select_map(self, index):
        self.map_index = index
        for name in self.MAP_FIELDS:
            setattr(self, name, self.maps[index][name])

    @property
    def keys_left(self):
        return sum(len(board['keys']) for board in self.maps)

    def travel(self):
        """Две карты сохраняют свои предметы и врагов при переходах туда/обратно."""
        if len(self.maps) < 2:
            return
        self.select_map(1 - self.map_index)
        self.player.cell = self.player.origin = self.player.target = self.maze.start
        self.player.progress = 1.0
        self.player.invincible = max(self.player.invincible, 2.0)
        self.portal_cooldown = 1.5

    def save_custom(self):
        if not self.custom:
            return False
        success = self.catalog.save(self.custom_settings, self.seed, self.custom_layout)
        self.notice = 'Уровень сохранен в каталоге!' if success else self.catalog.warning
        return success

    def load_custom(self, index):
        entry = self.catalog.levels[index]
        self.fields = [str(v) for v in entry['settings']]
        self.pending_seed = entry['seed']
        self.start(True, layout=entry['layout'] if entry['version'] == 3 else None)

    def open_custom_editor(self):
        if self.editor_settings != self.fields:
            if not self.start(True):
                return
            self.editor_settings = self.fields[:]
            self.editor_tool = 'wall'
            w, h, _ = self.custom_settings
            self.cell_size = min(34, 780 // w, 654 // h)
            self.offset = (40 + (780 - self.cell_size * w) // 2, 114 + (654 - self.cell_size * h) // 2)
        self.error = ''
        self.state = 'editor'

    def edit_custom_cell(self, position, tool):
        x = int((position[0] - self.offset[0]) // self.cell_size)
        y = int((position[1] - self.offset[1]) // self.cell_size)
        cell = (x, y)
        if (not 0 < x < self.maze.width - 1 or not 0 < y < self.maze.height - 1
                or cell in (self.maze.start, self.maze.exit)):
            return
        if tool == 'floor':
            self.maze.grid[y][x] = 0
        elif tool == 'wall' or self.maze.walkable(cell):
            for name in ITEM_FIELDS:
                getattr(self, name).discard(cell)
            if tool == 'wall':
                self.maze.grid[y][x] = 1
            elif tool != 'erase':
                getattr(self, tool).add(cell)
        self.error = ''
        self.notice = ''

    def apply_custom_editor(self, save=False):
        layout = {'grid': [row[:] for row in self.maze.grid], 'exit': list(self.maze.exit),
                  'items': {name: [list(cell) for cell in sorted(getattr(self, name))] for name in ITEM_FIELDS}}
        try:
            CustomLevels.validate_layout(self.custom_settings, layout)
        except ValueError as exc:
            self.error = str(exc)
            return
        self.error = ''
        self.custom_layout = layout
        if save:
            self.save_custom()
        else:
            self.pending_seed = self.seed
            self.start(True, layout=layout)

    def finish(self, won):
        self.total_distance += self.player.distance
        self.won = won
        self.state = 'result'
        if self.custom:
            mode = 'Кастом'
        elif self.level is None:
            mode = 'Тест'
        else:
            mode = f'С уровня {self.start_level + 1}'
        self.scores.add(self.score, mode, won)

    def action(self, action):
        if action != 'save_custom':
            self.notice = ''
        if action.startswith('level:'):
            self.start(level=int(action.split(':')[1]))
        elif action == 'test_level':
            self.start(level=None)
        elif action == 'retry':
            if self.custom:
                self.pending_seed = self.seed
            self.start(self.custom, self.start_level, layout=self.custom_layout)
        elif action == 'start':
            self.start()
        elif action == 'custom':
            self.editor_settings = None
            self.error = ''
            self.state = 'custom'
        elif action == 'custom_edit':
            self.open_custom_editor()
        elif action == 'editor_settings':
            self.error = ''
            self.state = 'custom'
        elif action.startswith('editor_tool:'):
            self.editor_tool = action.split(':', 1)[1]
        elif action == 'editor_play':
            self.apply_custom_editor()
        elif action == 'editor_save':
            self.apply_custom_editor(save=True)
        elif action == 'save_custom':
            self.save_custom()
        elif action.startswith('load:'):
            self.load_custom(int(action.split(':')[1]))
        elif action == 'catalog_prev':
            self.catalog_page = max(0, self.catalog_page - 1)
        elif action == 'catalog_next':
            self.catalog_page = min(max(0, (len(self.catalog.levels) - 1) // 7), self.catalog_page + 1)
        elif action == 'toggle_enemy_paths':
            self.show_enemy_paths = not self.show_enemy_paths
        elif action == 'quit':
            self.running = False
        elif action == 'resume':
            self.state = 'playing'
        else:
            self.state = action

    def events(self):
        for event in pygame.event.get():
            if event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION):
                event.pos = (event.pos[0] * self.WIDTH / self.window.get_width(),
                             event.pos[1] * self.HEIGHT / self.window.get_height())
            if event.type == pygame.QUIT:
                self.running = False
            elif event.type == pygame.WINDOWFOCUSLOST and self.state == 'playing':
                self.state = 'paused'
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    if self.state == 'editor':
                        self.action('editor_settings')
                    else:
                        self.state = 'paused' if self.state == 'playing' else ('playing' if self.state == 'paused' else 'menu')
                elif self.state == 'custom':
                    if event.key == pygame.K_TAB:
                        self.active_field = (self.active_field + 1) % 3
                    elif event.key == pygame.K_RETURN:
                        self.action('custom_edit')
                    elif event.key == pygame.K_BACKSPACE:
                        i = self.active_field
                        self.fields[i] = self.fields[i][:-1]
                    elif event.unicode in '0123456789' and event.unicode:
                        i = self.active_field
                        self.fields[i] = (self.fields[i] + event.unicode)[:2]
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if self.state == 'custom':
                    for i in range(3):
                        if pygame.Rect(610, 275 + i * 85, 130, 52).collidepoint(event.pos):
                            self.active_field = i
                for rect, action in self.ui.buttons:
                    if rect.collidepoint(event.pos):
                        self.action(action)
                        break
                else:
                    if self.state == 'editor':
                        self.edit_custom_cell(event.pos, self.editor_tool)
            elif self.state == 'editor':
                if event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
                    self.edit_custom_cell(event.pos, 'erase')
                elif event.type == pygame.MOUSEMOTION and event.buttons[0]:
                    self.edit_custom_cell(event.pos, self.editor_tool)

    def update(self, dt):
        if self.state != 'playing':
            return
        self.time_left = max(0, self.time_left - dt)
        self.portal_cooldown = max(0, self.portal_cooldown - dt)
        keys = pygame.key.get_pressed()
        direction = (0, 0)
        for pressed, vector in ((keys[pygame.K_LEFT] or keys[pygame.K_a], (-1, 0)),
                                (keys[pygame.K_RIGHT] or keys[pygame.K_d], (1, 0)),
                                (keys[pygame.K_UP] or keys[pygame.K_w], (0, -1)),
                                (keys[pygame.K_DOWN] or keys[pygame.K_s], (0, 1))):
            if pressed:
                direction = vector
                break
        self.player.update(dt, self.maze, direction)
        self.update_hazards(dt)
        cell = self.player.cell
        for collection, points in ((self.keys, 150), (self.coins, 50), (self.medkits, 0), (self.energy, 0),
                                   (self.shields, 0), (self.swords, 0)):
            if cell in collection:
                collection.remove(cell)
                self.score += points
                if collection is self.medkits:
                    self.player.hp = min(3, self.player.hp + 1)
                elif collection is self.energy:
                    self.player.boost = 6.0
                elif collection is self.shields:
                    self.player.shield = 10.0
                elif collection is self.swords:
                    self.player.sword = 10.0
        forecasts = {steps: self.maze.predict_player_cell(cell, self.player.target, steps)
                     for steps in {enemy.lookahead for enemy in self.enemies}}
        pursuer_positions = {enemy: enemy.cell for enemy in self.enemies} if self.level is None else {}
        for enemy in self.enemies[:]:
            goal = forecasts[enemy.lookahead]
            if enemy.pursuer in pursuer_positions:
                goal = self.maze.flank_target(pursuer_positions[enemy.pursuer], goal)
            enemy.chase(dt, self.maze, goal, self.player.boost > 0, self.survival_active)
            px, py = self.player.position
            ex, ey = enemy.position
            if math.hypot(px - ex, py - ey) < 0.8:
                if self.player.sword > 0:
                    self.enemies.remove(enemy)
                    self.score += 100
                elif self.player.shield <= 0 and self.player.invincible <= 0:
                    self.player.hp -= 1
                    self.player.invincible = 2.5
        if self.player.hp <= 0 or self.time_left <= 0:
            self.finish(False)
        elif self.portal and cell == self.portal and self.portal_cooldown <= 0:
            self.travel()
        elif cell == self.maze.exit and self.keys_left == 0 and self.map_index == len(self.maps) - 1:
            # Бонус за время и экономию пути стимулирует искать короткий маршрут.
            self.score += int(self.time_left) * 10 + max(0, 1000 - self.player.distance * 2)
            if not self.is_campaign or self.level == len(self.LEVELS) - 1:
                self.finish(True)
            else:
                self.total_distance += self.player.distance
                self.level += 1
                self.state = 'level_complete'

    def center(self, position):
        s = self.cell_size
        return (int(self.offset[0] + (position[0] + 0.5) * s),
                int(self.offset[1] + (position[1] + 0.5) * s))

    def draw_enemy_paths(self):
        dash = max(3, self.cell_size // 5)
        gap = max(2, self.cell_size // 7)
        width = max(1, self.cell_size // 12)
        for enemy in self.enemies:
            color = enemy.color
            points = [self.center(enemy.position), *map(self.center, enemy.route[1:])]
            for (x, y), (next_x, next_y) in zip(points, points[1:]):
                dx, dy = next_x - x, next_y - y
                length = abs(dx) + abs(dy)
                for start in range(0, length, dash + gap):
                    end = min(start + dash - 1, length)
                    pygame.draw.line(self.screen, color,
                                     (x + dx * start // length, y + dy * start // length),
                                     (x + dx * end // length, y + dy * end // length), width)

    def draw_maze(self, show_grid=False):
        s = self.cell_size
        for y, row in enumerate(self.maze.grid):
            for x, wall in enumerate(row):
                rect = pygame.Rect(self.offset[0] + x * s, self.offset[1] + y * s, s, s)
                pygame.draw.rect(self.screen, WALL if wall else BG, rect)
                if show_grid:
                    pygame.draw.rect(self.screen, (36, 39, 43), rect, 1)

    def draw_items(self):
        s = self.cell_size
        for cell in self.coins:
            pygame.draw.circle(self.screen, GOLD, self.center(cell), max(3, s // 7))
        for cell in self.keys:
            cx, cy = self.center(cell)
            pygame.draw.circle(self.screen, GOLD, (cx - s // 7, cy), max(3, s // 6), 2)
            pygame.draw.line(self.screen, GOLD, (cx, cy), (cx + s // 3, cy), 3)
            pygame.draw.line(self.screen, GOLD, (cx + s // 3, cy), (cx + s // 3, cy + s // 6), 2)
        for cell in self.medkits:
            cx, cy = self.center(cell)
            pygame.draw.line(self.screen, GREEN, (cx - s // 4, cy), (cx + s // 4, cy), 4)
            pygame.draw.line(self.screen, GREEN, (cx, cy - s // 4), (cx, cy + s // 4), 4)
        for cell in self.energy:
            cx, cy = self.center(cell)
            pygame.draw.polygon(self.screen, CYAN, [(cx + 3, cy - s // 3), (cx - s // 4, cy + 1),
                                                  (cx, cy + 1), (cx - 3, cy + s // 3), (cx + s // 4, cy - 1), (cx, cy - 1)])
        for collection, color, symbol in ((self.shields, CYAN, 'shield'), (self.swords, WHITE, 'sword')):
            for cell in collection:
                cx, cy = self.center(cell)
                r = max(4, s // 3)
                if symbol == 'shield':
                    pygame.draw.polygon(self.screen, color, [(cx-r, cy-r), (cx+r, cy-r),
                                                            (cx+r, cy), (cx, cy+r), (cx-r, cy)], 2)
                else:
                    pygame.draw.line(self.screen, color, (cx-r, cy+r), (cx+r, cy-r), 3)
                    pygame.draw.line(self.screen, GOLD, (cx-r, cy), (cx, cy+r), 3)
    def draw_board(self):
        s = self.cell_size
        self.draw_maze()
        if self.show_enemy_paths:
            self.draw_enemy_paths()
        exit_color = GREEN if self.keys_left == 0 and self.map_index == len(self.maps) - 1 else MUTED
        exit_center = self.center(self.maze.exit)
        pygame.draw.circle(self.screen, exit_color, exit_center, max(4, s // 2 - 2), 2)
        pygame.draw.circle(self.screen, exit_color, exit_center, max(2, s // 5))
        self.draw_items()
        if self.portal:
            cx, cy = self.center(self.portal)
            pygame.draw.ellipse(self.screen, PURPLE, (cx-s//3, cy-s//2+1, max(6, s*2//3), s-2), 3)
        enemy_color = RED
        if self.level is not None and self.player.boost and not self.survival_active:
            enemy_color = (127, 133, 169)
        for enemy in self.enemies:
            cx, cy = self.center(enemy.position)
            r = max(5, s // 3)
            pygame.draw.circle(self.screen, enemy_color if enemy.color == RED else enemy.color, (cx, cy), r)
            pygame.draw.circle(self.screen, WHITE, (cx - r // 3, cy - 1), 2)
            pygame.draw.circle(self.screen, WHITE, (cx + r // 3, cy - 1), 2)
        if not self.player.invincible or int(self.anim * 10) % 2 == 0:
            cx, cy = self.center(self.player.position)
            rect = pygame.Rect(0, 0, max(8, int(s * .65)), max(8, int(s * .65)))
            rect.center = cx, cy
            pygame.draw.rect(self.screen, CYAN if self.player.boost else BLUE, rect, border_radius=4)
        cx, cy = self.center(self.player.position)
        if self.player.shield:
            pygame.draw.circle(self.screen, CYAN, (cx, cy), max(7, s // 2), 2)
        if self.player.sword:
            pygame.draw.line(self.screen, WHITE, (cx, cy), (cx+s//2, cy-s//2), 3)
        if self.is_campaign:
            displayed_level = self.level if self.state == 'level_complete' else self.level + 1
            level_label = f'{displayed_level:02} / 08'
        else:
            level_label = 'Кастом' if self.custom else 'Тест'
        values = [('УРОВЕНЬ', level_label, 40),
                  ('ЗДОРОВЬЕ', f'{self.player.hp} / 3', 245),
                  ('ОЧКИ', str(self.score), 430),
                  ('КЛЮЧИ', f'{self.required_keys - self.keys_left} / {self.required_keys}', 610),
                  ('КАРТА', f'{self.map_index + 1} / {len(self.maps)}', 780)]
        for label, value, x in values:
            self.ui.text(label, x, 20, 16, MUTED)
            self.ui.text(value, x, 43, 28)
        seconds = math.ceil(self.time_left)
        self.ui.text('ВРЕМЯ', 960, 20, 16, MUTED)
        self.ui.text(f'{seconds // 60:02}:{seconds % 60:02}', 960, 43, 28, RED if seconds < 30 else WHITE)
        pygame.draw.line(self.screen, WALL, (40, 89), (1080, 89))
        effects = []
        for name, duration in (('Щит', self.player.shield), ('Меч', self.player.sword), ('Энергия', self.player.boost)):
            if duration:
                effects.append(f'{name} {math.ceil(duration)}с')
        self.ui.text('  /  '.join(effects) or 'Соберите ключи. Найдите выход.', 40, 108, 18, BLUE if effects else MUTED)
        if self.is_campaign and self.level >= 3:
            self.ui.text(f'Враги {len(self.enemies)}   +1 через {math.ceil(self.SPAWN_INTERVAL - self.spawn_elapsed)}с', 470, 110, 16, MUTED)
        if self.is_campaign and self.level >= 4:
            phase = self.level_elapsed % self.SURVIVAL_INTERVAL
            remaining = self.SURVIVAL_DURATION - phase if self.survival_active else self.SURVIVAL_INTERVAL - phase
            label = f'ВЫЖИВАНИЕ  {math.ceil(remaining)}с' if self.survival_active else f'Выживание через {math.ceil(remaining)}с'
            self.ui.text(label, 825, 108, 18, RED if self.survival_active else MUTED)
            if self.survival_active:
                pygame.draw.rect(self.screen, RED, (40, 139, int(1040 * remaining / self.SURVIVAL_DURATION), 2))
        self.ui.text('WASD / стрелки   ·   Esc — пауза', 40, 807, 16, MUTED)
        hint = 'Портал в левой стене — другая карта' if self.portal else 'Щит защищает. Меч уничтожает врагов.'
        self.ui.text(hint, 700, 807, 16, MUTED)

    def draw_menu(self):
        self.ui.text('SMART MAZE', 100, 120, 16, BLUE)
        self.ui.text('Умный лабиринт', 100, 180, 44)
        self.ui.text('Найдите свой путь.', 100, 245, 22, MUTED)
        for i, (label, action) in enumerate((('Играть', 'levels'), ('Кастомный режим', 'custom'),
                                            ('Сохраненные уровни', 'catalog'), ('Рекорды', 'scores'),
                                            ('Тест', 'toggle_enemy_paths'), ('Выход', 'quit'))):
            rect = pygame.Rect(100, 338 + i * 65, 400, 52)
            self.ui.button(label, rect, action)
            if action == 'toggle_enemy_paths':
                status = 'Вкл.' if self.show_enemy_paths else 'Выкл.'
                self.ui.text(status, rect.right - 44, rect.centery, 16,
                             BLUE if self.show_enemy_paths else MUTED, center=True)
        pygame.draw.line(self.screen, WALL, (600, 180), (600, 650))
        self.ui.text('08', 690, 170, 112, BLUE)
        self.ui.text('уровней', 700, 310, 22, MUTED)
        for i, line in enumerate(('Обходные пути.', 'Две карты. Один выход.', 'Выживание каждые 10 секунд.')):
            self.ui.text(line, 700, 405 + i * 40, 18, MUTED)
        pygame.draw.line(self.screen, WALL, (100, 735), (1020, 735))
        self.ui.text('Выберите уровень и начните с него.', 100, 760, 16, MUTED)

    def draw_levels(self):
        self.ui.text('КАМПАНИЯ', 64, 62, 16, BLUE)
        self.ui.text('Выбор уровня', 64, 105, 44)
        self.ui.text('Все уровни открыты. После победы можно перейти к следующему.', 64, 171, 18, MUTED)
        for index, (w, h, enemies, _) in enumerate(self.LEVELS):
            x, y = 64 + (index % 4) * 252, 245 + (index // 4) * 238
            self.ui.button('', (x, y, 236, 212), f'level:{index}')
            self.ui.text(f'{index + 1:02}', x + 20, y + 18, 64, BLUE)
            self.ui.text(f'{w} × {h}   /   {enemies} врагов', x + 20, y + 105, 18, WHITE)
            self.ui.text('2 карты · спавн' if index >= 3 else '1 карта', x + 20, y + 145, 16, MUTED)
            if index >= 4:
                self.ui.text('Режим выживания', x + 20, y + 174, 16, RED)
        self.ui.button('Назад', (64, 752, 180, 48), 'menu')
        self.ui.button('Тест', (264, 752, 180, 48), 'test_level')

    def draw_custom_editor(self):
        self.ui.text('Редактор лабиринта', 40, 30, 44)
        self.ui.text('ЛКМ рисует выбранным инструментом. ПКМ убирает предмет.', 40, 85, 18, MUTED)
        self.draw_maze(show_grid=True)
        self.draw_items()
        radius = max(4, self.cell_size // 3)
        pygame.draw.circle(self.screen, BLUE, self.center(self.maze.start), radius)
        pygame.draw.circle(self.screen, GREEN, self.center(self.maze.exit), radius, 2)

        self.ui.text('Инструменты', 852, 57, 22)
        for index, (tool, label) in enumerate(self.EDITOR_TOOLS):
            rect = pygame.Rect(850, 102 + index * 44, 230, 38)
            self.ui.button(label, rect, f'editor_tool:{tool}')
            if self.editor_tool == tool:
                pygame.draw.rect(self.screen, BLUE, rect, 2, border_radius=5)

        self.ui.text(f'Ключи {len(self.keys)} / 3', 850, 515, 18, MUTED)
        self.ui.button('Играть', (850, 555, 230, 52), 'editor_play')
        self.ui.button('Сохранить уровень', (850, 617, 230, 52), 'editor_save')
        self.ui.button('Настройки', (850, 679, 230, 52), 'editor_settings')
        self.ui.text('Голубой — старт. Зелёный — выход.', 40, 779, 18, MUTED)
        self.ui.text(self.error, 40, 806, 18, RED)

    def draw(self):
        self.screen.fill(BG)
        self.ui.buttons = []
        if self.state in ('playing', 'paused', 'level_complete'):
            self.draw_board()
            if self.state != 'playing':
                veil = pygame.Surface(self.screen.get_size(), pygame.SRCALPHA)
                veil.fill((5, 10, 20, 215))
                self.screen.blit(veil, (0, 0))
                paused = self.state == 'paused'
                self.ui.text('Пауза' if paused else f'Уровень {self.level} пройден!', 560, 300, 44, center=True)
                self.ui.button('Продолжить', (400, 390, 320, 56), 'resume' if paused else 'next')
                self.ui.button('В меню', (400, 470, 320, 56), 'menu')
                if self.custom:
                    self.ui.button('Сохранить уровень', (400, 550, 320, 56), 'save_custom')
        elif self.state == 'menu':
            self.draw_menu()
        elif self.state == 'levels':
            self.draw_levels()
        elif self.state == 'editor':
            self.draw_custom_editor()
        elif self.state == 'custom':
            self.ui.text('Кастомный лабиринт', 560, 160, 44, center=True)
            for i, label in enumerate(('Ширина (9–51, нечетная)', 'Высота (9–35, нечетная)', 'Враги на 100 клеток (0–10)')):
                y = 275 + i * 85
                self.ui.text(label, 280, y + 12)
                rect = pygame.Rect(610, y, 130, 52)
                pygame.draw.rect(self.screen, PANEL, rect, border_radius=8)
                pygame.draw.rect(self.screen, BLUE if i == self.active_field else MUTED, rect, 2, border_radius=8)
                self.ui.text(self.fields[i] + ('|' if i == self.active_field and int(self.anim * 2) % 2 else ''), 630, y + 10)
            self.ui.text('Tab — следующее поле. Enter — открыть редактор.', 560, 560, 18, MUTED, True)
            self.ui.text(self.error, 560, 603, 18, RED, True)
            self.ui.button('Открыть редактор', (390, 650, 340, 56), 'custom_edit')
            self.ui.button('Назад', (390, 725, 340, 56), 'menu')
        elif self.state == 'catalog':
            self.ui.text('Сохраненные уровни', 560, 100, 44, center=True)
            self.ui.text('Нажмите на уровень, чтобы начать его заново', 560, 165, 18, MUTED, True)
            for i, entry in enumerate(self.catalog.levels[self.catalog_page*7:self.catalog_page*7+7]):
                self.ui.button(entry['name'], (220, 215 + i*63, 680, 52), f'load:{self.catalog_page*7+i}')
            if not self.catalog.levels:
                self.ui.text('Сохраните уровень в редакторе или в меню паузы.', 560, 360, 22, MUTED, True)
            self.ui.button('<', (220, 690, 90, 50), 'catalog_prev')
            self.ui.button('>', (810, 690, 90, 50), 'catalog_next')
            self.ui.button('Назад', (390, 735, 340, 56), 'menu')
        elif self.state == 'scores':
            self.ui.text('Личные рекорды', 560, 90, 44, center=True)
            self.ui.text('Очки        Режим               Результат           Дата', 170, 165, 22, MUTED)
            for i, row in enumerate(self.scores.records):
                y = 215 + i * 44
                self.ui.text(f'{i + 1:2}.  {row["score"]}', 125, y, 22, GOLD)
                self.ui.text(row['mode'], 330, y)
                self.ui.text('Победа' if row['won'] else 'Поражение', 550, y)
                self.ui.text(row['date'], 770, y, 18, MUTED)
            if not self.scores.records:
                self.ui.text('Рекордов пока нет. Начните первую игру!', 560, 350, 22, MUTED, True)
            self.ui.button('Назад', (390, 735, 340, 56), 'menu')
        elif self.state == 'result':
            self.ui.text('Лабиринт покорен!' if self.won else 'Попробуйте еще раз', 560, 245, 44, GREEN if self.won else RED, True)
            self.ui.text(f'Очки: {self.score}', 560, 335, 28, GOLD, True)
            self.ui.text(f'Пройдено клеток: {self.total_distance}', 560, 390, 22, MUTED, True)
            self.ui.button('Играть снова', (390, 470, 340, 56), 'retry')
            self.ui.button('Рекорды', (390, 545, 340, 56), 'scores')
            self.ui.button('В меню', (390, 620, 340, 56), 'menu')
        message = self.scores.warning or self.catalog.warning or self.notice
        if message:
            self.ui.text(message, 560, 835, 16, GOLD, True)
        pygame.transform.smoothscale(self.screen, self.window.get_size(), self.window)
        pygame.display.flip()

    def run(self):
        try:
            self.draw()
            while self.running:
                dt = min(self.clock.tick(60) / 1000, 0.05)
                self.anim += dt
                self.events()
                if self.state == 'next':
                    self.load_level()
                self.update(dt)
                self.draw()
        finally:
            pygame.quit()


def smoke_test(report_path):
    """Проверка собранного приложения без ручного прохождения восьми уровней."""
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        game = Game(Path(folder) / 'scores.json')
        game.draw()
        game.start()
        for level in range(len(game.LEVELS)):
            game.level = level
            game.load_level()
            for index in range(len(game.maps)):
                game.select_map(index)
                game.draw()
                assert game.maze.astar(game.maze.start, game.maze.exit)
            for board in game.maps:
                board['keys'].clear()
            game.enemies.clear()
            game.player.cell = game.player.origin = game.player.target = game.maze.exit
            game.player.progress = 1.0
            game.update(0)
        assert game.state == 'result' and game.won
        game.draw()
        game.start(level=4)
        count = len(game.enemies)
        game.update_hazards(10.1)
        assert game.survival_active and len(game.enemies) == count + 2
        assert game.enemies[0].effective_speed(True, True) > 6.8
        game.draw()
        game.update_hazards(3)
        assert not game.survival_active
        for state in ('menu', 'levels', 'custom', 'catalog', 'scores'):
            game.state = state
            game.draw()
        pygame.quit()
    Path(report_path).write_text(json.dumps(dict(passed=True, platform=sys.platform,
                                                levels=len(Game.LEVELS)), indent=2), encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--smoke-test':
        smoke_test(sys.argv[2])
    else:
        Game().run()
