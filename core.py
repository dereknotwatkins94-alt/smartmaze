"""Граф лабиринта и надежное хранение рекордов — без зависимости от pygame."""
import heapq
import json
import random
from datetime import datetime
from pathlib import Path

ITEM_FIELDS = ('keys', 'coins', 'medkits', 'energy', 'shields', 'swords')


class Maze:
    """Связный лабиринт: DFS со стеком и дополнительные проходы для обходов."""

    def __init__(self, width=15, height=15, rng=None, *, grid=None, exit_cell=None):
        if not (9 <= width <= 51 and 9 <= height <= 35 and width % 2 and height % 2):
            raise ValueError('Размеры должны быть нечетными: ширина 9–51, высота 9–35.')
        self.width, self.height = width, height
        self.start = (1, 1)
        if grid is None:
            self._generate(rng or random.Random())
        else:
            self.grid = [row[:] for row in grid]
        self._refresh_paths()
        self.exit = exit_cell if exit_cell is not None else max(self.distances, key=self.distances.get)

    def _generate(self, rng):
        width, height = self.width, self.height
        self.grid = [[1] * width for _ in range(height)]
        self.grid[1][1] = 0
        stack = [self.start]
        # Каждая комната посещается ровно один раз. Рекурсия не используется.
        while stack:
            x, y = stack[-1]
            candidates = [(x + dx, y + dy) for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2))
                          if 0 < x + dx < width - 1 and 0 < y + dy < height - 1
                          and self.grid[y + dy][x + dx]]
            if candidates:
                nx, ny = rng.choice(candidates)
                self.grid[(y + ny) // 2][(x + nx) // 2] = 0
                self.grid[ny][nx] = 0
                stack.append((nx, ny))
            else:
                stack.pop()
        # Пробиваем дополнительные перегородки: появляются циклы и пути отхода.
        walls = [(x, y) for y in range(1, height - 1) for x in range(1, width - 1)
                 if self.grid[y][x] and ((x % 2 == 0 and y % 2 == 1)
                                        or (x % 2 == 1 and y % 2 == 0))]
        rng.shuffle(walls)
        for x, y in walls[:max(3, len(walls) // 3)]:
            self.grid[y][x] = 0

    def _refresh_paths(self):
        self.passages = [(x, y) for y in range(self.height) for x in range(self.width) if not self.grid[y][x]]
        distances = {self.start: 0}
        queue = [self.start]
        for cell in queue:
            for neighbor in self.neighbors(cell):
                if neighbor not in distances:
                    distances[neighbor] = distances[cell] + 1
                    queue.append(neighbor)
        self.distances = distances

    def walkable(self, cell):
        x, y = cell
        return 0 <= x < self.width and 0 <= y < self.height and self.grid[y][x] == 0

    def neighbors(self, cell):
        x, y = cell
        return [p for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)) if self.walkable(p)]

    def visible_in_corridor(self, start, goal, distance):
        """Проверяет видимость по прямому проходу с учетом стен."""
        x, y = start
        goal_x, goal_y = goal
        if x == goal_x and abs(y - goal_y) <= distance:
            return all(self.walkable((x, row)) for row in range(min(y, goal_y), max(y, goal_y) + 1))
        return (y == goal_y and abs(x - goal_x) <= distance
                and all(self.walkable((column, y)) for column in range(min(x, goal_x), max(x, goal_x) + 1)))

    def predict_player_cell(self, cell, next_cell, steps=2):
        """Прогноз по проходам от текущей клетки с учетом начатого шага."""
        if steps < 1 or next_cell == cell:
            return cell
        for _ in range(steps - 1):
            x, y = next_cell
            straight = (2 * x - cell[0], 2 * y - cell[1])
            if self.walkable(straight):
                cell, next_cell = next_cell, straight
            else:
                turns = [neighbor for neighbor in self.neighbors(next_cell) if neighbor != cell]
                if len(turns) != 1:
                    break
                cell, next_cell = next_cell, turns[0]
        return next_cell

    def flank_target(self, pursuer, intercept):
        """Удваивает вектор от преследователя до прогноза и выбирает проходимую цель."""
        x, y = 2 * intercept[0] - pursuer[0], 2 * intercept[1] - pursuer[1]
        if self.walkable((x, y)):
            return (x, y)
        return min(self.passages, key=lambda cell: (cell[0] - x)**2 + (cell[1] - y)**2)

    def astar(self, start, goal):
        """A*: бинарная куча, стоимость g и допустимая манхэттенская эвристика."""
        if not self.walkable(start) or not self.walkable(goal):
            return []
        frontier = [(0, 0, start)]
        cost, parent = {start: 0}, {}
        while frontier:
            _, g, current = heapq.heappop(frontier)
            if g != cost[current]:
                continue  # Устаревшая запись в очереди с приоритетами.
            if current == goal:
                path = [goal]
                while path[-1] != start:
                    path.append(parent[path[-1]])
                return path[::-1]
            for neighbor in self.neighbors(current):
                ng = g + 1
                if ng < cost.get(neighbor, float('inf')):
                    cost[neighbor], parent[neighbor] = ng, current
                    h = abs(neighbor[0] - goal[0]) + abs(neighbor[1] - goal[1])
                    heapq.heappush(frontier, (ng + h, ng, neighbor))
        return []


class HighScores:
    """Проверка схемы JSON и атомарная замена файла при сохранении."""

    def __init__(self, path):
        self.path = Path(path)
        self.records, self.warning = [], ''
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(data, list):
                raise ValueError('Ожидался список')
            for row in data:
                if (not isinstance(row, dict) or type(row.get('score')) is not int
                        or row['score'] < 0 or not isinstance(row.get('mode'), str)
                        or not isinstance(row.get('date'), str) or type(row.get('won')) is not bool):
                    raise ValueError('Неверная запись')
            self.records = sorted(data, key=lambda row: row['score'], reverse=True)[:10]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            self.warning = 'Рекорды недоступны или повреждены. Начат новый список.'

    def add(self, score, mode, won):
        self.records.append(dict(score=max(0, int(score)), mode=mode, won=won,
                                 date=datetime.now().strftime('%d.%m.%Y %H:%M')))
        self.records = sorted(self.records, key=lambda row: row['score'], reverse=True)[:10]
        temporary = self.path.with_suffix('.tmp')
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(self.records, ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(self.path)
            self.warning = ''
            return True
        except OSError:
            self.warning = 'Не удалось сохранить рекорд: проверьте доступ к папке.'
            return False


class CustomLevels:
    """Каталог воспроизводимых уровней с поддержкой отредактированных карт."""

    def __init__(self, path):
        self.path = Path(path)
        self.levels = []
        self.warning = ''
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(data, list) or len(data) > 30:
                raise ValueError
            for item in data:
                w, h, density = item['settings']
                if (not all(type(v) is int for v in (w, h, density, item['seed']))
                        or not 9 <= w <= 51 or not 9 <= h <= 35 or not w % 2 or not h % 2
                        or not 0 <= density <= 10 or not isinstance(item['name'], str)
                        or item.get('version') not in (2, 3)):
                    raise ValueError
                if item['version'] == 3:
                    self.validate_layout(item['settings'], item['layout'])
            self.levels = data
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError):
            self.warning = 'Каталог уровней поврежден или недоступен.'

    @staticmethod
    def validate_layout(settings, layout):
        w, h, _ = settings
        if not isinstance(layout, dict):
            raise ValueError('Некорректная карта.')
        grid, items = layout.get('grid'), layout.get('items')
        exit_cell = layout.get('exit')
        if (not isinstance(grid, list) or len(grid) != h
                or any(not isinstance(row, list) or len(row) != w
                       or any(type(tile) is not int or tile not in (0, 1) for tile in row) for row in grid)):
            raise ValueError('Некорректная сетка стен.')
        if not all(grid[0]) or not all(grid[-1]) or any(not row[0] or not row[-1] for row in grid):
            raise ValueError('Граница карты должна быть закрыта.')
        if not isinstance(exit_cell, list) or len(exit_cell) != 2 or any(type(v) is not int for v in exit_cell):
            raise ValueError('Некорректная клетка выхода.')
        maze = Maze(w, h, grid=grid, exit_cell=tuple(exit_cell))
        if (not maze.walkable(maze.start) or maze.exit == maze.start
                or maze.exit not in maze.distances):
            raise ValueError('Откройте проход от старта к выходу.')
        if not isinstance(items, dict) or set(items) != set(ITEM_FIELDS) or not all(
                isinstance(cells, list) for cells in items.values()):
            raise ValueError('Некорректный список предметов.')
        if len(items['keys']) != 3:
            raise ValueError('На карте должно быть ровно три ключа.')
        occupied = {maze.start, maze.exit}
        for cells in items.values():
            for entry in cells:
                if not isinstance(entry, list) or len(entry) != 2 or any(type(v) is not int for v in entry):
                    raise ValueError('Некорректная клетка предмета.')
                cell = tuple(entry)
                if cell in occupied:
                    raise ValueError('Размещайте предметы в отдельных клетках.')
                if cell not in maze.distances:
                    raise ValueError('Откройте проход от старта ко всем предметам.')
                occupied.add(cell)

    def save(self, settings, seed, layout=None):
        w, h, density = settings
        # Валидируем и собственный API, а не только пользовательский ввод.
        if (not all(type(v) is int for v in (w, h, density, seed))
                or not 9 <= w <= 51 or not 9 <= h <= 35 or not w % 2 or not h % 2
                or not 0 <= density <= 10):
            raise ValueError('Неверные параметры уровня')
        entry = dict(version=2, settings=list(settings), seed=seed,
                     name=f'{w}x{h} / враги {density}% / {datetime.now():%d.%m %H:%M}')
        if layout is not None:
            self.validate_layout(settings, layout)
            entry.update(version=3, layout=layout)
        records = ([entry] + self.levels)[:30]
        temporary = self.path.with_suffix('.tmp')
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(self.path)
        except OSError:
            self.warning = 'Не удалось сохранить уровень. Проверьте доступ к папке.'
            return False
        self.levels, self.warning = records, ''
        return True
