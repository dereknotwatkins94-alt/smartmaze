import os
import random
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame

from core import ITEM_FIELDS, CustomLevels, Maze
from main import BG, GREEN, PURPLE, RED, WALL, YELLOW, Enemy, Game, Player


def maze_with_passages(*passages):
    maze = Maze(9, 9, random.Random(0))
    maze.grid = [[int((x, y) not in passages) for x in range(maze.width)]
                 for y in range(maze.height)]
    maze.passages = list(passages)
    return maze


class PlayerPredictionTests(unittest.TestCase):
    def test_prefers_two_steps_straight_when_turn_is_also_open(self):
        maze = maze_with_passages((2, 2), (3, 2), (4, 2), (3, 3))

        self.assertEqual(maze.predict_player_cell((2, 2), (3, 2)), (4, 2))
        self.assertEqual(maze.predict_player_cell((4, 2), (3, 2)), (2, 2))

    def test_follows_forced_turn_without_moving_through_wall(self):
        maze = maze_with_passages((2, 2), (3, 2), (3, 3))

        self.assertEqual(maze.predict_player_cell((2, 2), (3, 2)), (3, 3))

    def test_stops_prediction_at_dead_end_or_ambiguous_turn(self):
        for turns in ((), ((3, 1), (3, 3))):
            with self.subTest(turns=turns):
                maze = maze_with_passages((2, 2), (3, 2), *turns)
                self.assertEqual(maze.predict_player_cell((2, 2), (3, 2)), (3, 2))

    def test_stationary_player_is_own_prediction(self):
        maze = maze_with_passages((2, 2), (3, 2), (4, 2))

        self.assertEqual(maze.predict_player_cell((3, 2), (3, 2)), (3, 2))

    def test_five_step_prediction_follows_two_forced_turns(self):
        maze = maze_with_passages((1, 2), (2, 2), (3, 2), (3, 3), (3, 4), (4, 4))

        self.assertEqual(maze.predict_player_cell((1, 2), (2, 2), 5), (4, 4))
        self.assertEqual(maze.predict_player_cell((1, 2), (2, 2), 2), (3, 2))

    def test_random_enemy_uses_only_open_neighbors_when_player_is_out_of_sight(self):
        passages = [(x, y) for x in range(1, 5) for y in range(1, 5)]
        maze = maze_with_passages(*passages, (7, 1), (7, 4))
        first = Enemy((2, 2), 1, wander_rng=random.Random(12))
        second = Enemy((2, 2), 1, wander_rng=random.Random(12))
        visited = set()
        for _ in range(20):
            first.chase(1, maze, (7, 1), slowed=False)
            second.chase(1, maze, (7, 4), slowed=False)
            self.assertEqual(first.route, second.route)
            self.assertIn(first.target, maze.neighbors(first.cell))
            visited.add(first.target)
        self.assertGreater(len(visited), 2)

    def test_corridor_visibility_checks_range_direction_and_walls(self):
        passages = [(x, 1) for x in range(1, 8)] + [(6, y) for y in range(2, 7)]
        maze = maze_with_passages(*passages)

        self.assertTrue(maze.visible_in_corridor((1, 1), (6, 1), 5))
        self.assertTrue(maze.visible_in_corridor((6, 6), (6, 1), 5))
        self.assertFalse(maze.visible_in_corridor((1, 1), (7, 1), 5))
        self.assertFalse(maze.visible_in_corridor((5, 1), (6, 2), 5))
        maze.grid[1][3] = 1
        self.assertFalse(maze.visible_in_corridor((1, 1), (6, 1), 5))

    def test_flank_target_doubles_both_components_of_the_vector(self):
        maze = maze_with_passages((3, 3), (5, 4), (7, 5))

        self.assertEqual(maze.flank_target((3, 3), (5, 4)), (7, 5))

    def test_flank_target_uses_nearest_passage_when_in_wall_or_outside_map(self):
        maze = maze_with_passages(*((x, 3) for x in range(1, 8)), (3, 1), (3, 2), (6, 4))

        self.assertEqual(maze.flank_target((3, 1), (5, 3)), (6, 4))
        self.assertEqual(maze.flank_target((2, 3), (6, 3)), (7, 3))


class PredictiveEnemyGameTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(pygame.quit)
        self.game = Game(Path(directory.name) / 'scores.json')
        self.game.pending_seed = 42

    def click(self, point, button=1):
        game = self.game
        x, y = point
        position = (int(x * game.window.get_width() / Game.WIDTH),
                    int(y * game.window.get_height() / Game.HEIGHT))
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button, pos=position))
        game.events()

    def click_button(self, action):
        self.game.draw()
        button = next(rect for rect, name in self.game.ui.buttons if name == action)
        self.click(button.center)

    def test_yellow_chases_current_player_cell_and_wanders_after_losing_sight(self):
        game = self.game
        game.start()
        game.maze = maze_with_passages(*((x, 3) for x in range(1, 8)), (6, 4))
        game.energy.clear()
        yellow = Enemy((1, 3), 2.0, wander_rng=random.Random(12))
        game.enemies[:] = [yellow]
        game.player = Player((6, 3))

        keys = defaultdict(bool, {pygame.K_s: True})
        with patch.object(pygame.key, 'get_pressed', return_value=keys):
            game.update(0)
        self.assertEqual(game.player.target, (6, 4))
        self.assertEqual(yellow.route, game.maze.astar(yellow.cell, game.player.cell))
        self.assertEqual(yellow.route[-1], (6, 3))

        game.player.progress = yellow.progress = 0.95
        game.update(0.05)
        self.assertEqual(game.player.cell, (6, 4))
        self.assertEqual(len(yellow.route), 2)
        self.assertIn(yellow.route[-1], game.maze.neighbors(yellow.cell))

        game.player = Player((6, 3))
        yellow.progress = 0.95
        game.update(0.05)
        self.assertEqual(yellow.route, game.maze.astar(yellow.cell, game.player.cell))
        self.assertEqual(yellow.route[-1], (6, 3))

    def test_enemy_types_choose_different_steps_during_game_update(self):
        game = self.game
        game.start()
        game.maze = maze_with_passages((3, 3), (4, 3), (5, 3), (6, 3))
        game.player = Player((3, 3))
        ordinary = Enemy((4, 3), 1.5)
        predictive = Enemy((4, 3), 1.5, predictive=True)
        game.enemies[:] = [ordinary, predictive]

        keys = defaultdict(bool, {pygame.K_RIGHT: True})
        with patch.object(pygame.key, 'get_pressed', return_value=keys):
            game.update(0.01)

        self.assertEqual(game.player.target, (4, 3))
        self.assertEqual(ordinary.target, (3, 3))
        self.assertEqual(predictive.target, (5, 3))
        self.assertEqual(predictive.cell, (4, 3))

    def test_campaign_adds_green_and_yellow_to_existing_enemies_on_each_map(self):
        expected = ((4, 1), (5, 1), (6, 1), (6, 1), (7, 2), (8, 2), (9, 2), (10, 3))
        for level, (total, predictive_count) in enumerate(expected):
            with self.subTest(level=level + 1):
                self.game.pending_seed = 42
                self.game.start(level=level)
                for board in self.game.maps:
                    enemies = board['enemies']
                    self.assertEqual(len(enemies), total)
                    self.assertEqual(len({enemy.cell for enemy in enemies}), total)
                    self.assertEqual(sum(enemy.predictive for enemy in enemies), predictive_count)
                    self.assertEqual(sum(enemy.lookahead == 5 for enemy in enemies), 1)
                    self.assertEqual(sum(enemy.wander_rng is not None for enemy in enemies), 1)

    def test_custom_map_save_restores_same_enemy_types_and_positions(self):
        game = self.game
        game.fields = ['21', '21', '10']
        game.start(custom=True)
        original = [(enemy.cell, enemy.predictive) for enemy in game.enemies]

        self.assertEqual(len(original), 20)
        self.assertEqual(sum(predictive for _, predictive in original), 7)
        self.assertTrue(game.save_custom())
        game.load_custom(0)
        self.assertEqual([(enemy.cell, enemy.predictive) for enemy in game.enemies], original)

        game.fields[2] = '0'
        game.start(custom=True)
        self.assertEqual(game.enemies, [])

    def test_periodic_spawn_can_choose_any_of_the_four_enemy_types(self):
        game = self.game
        game.start(level=3)
        initial_count = len(game.enemies)
        inactive_count = len(game.maps[1]['enemies'])
        colors = (RED, PURPLE, YELLOW, GREEN)
        chosen_colors = iter(colors)
        choose_cell = game.rng.choice

        def choose(options):
            if isinstance(options, tuple):
                self.assertCountEqual(options, colors)
                return next(chosen_colors)
            return choose_cell(options)

        with patch.object(game.rng, 'choice', side_effect=choose):
            game.update_hazards(game.SPAWN_INTERVAL - 1)
            self.assertEqual(len(game.enemies), initial_count)
            game.update_hazards(1)
            game.update_hazards(3 * game.SPAWN_INTERVAL)

        spawned = game.enemies[initial_count:]
        self.assertEqual([enemy.color for enemy in spawned], list(colors))
        self.assertEqual([enemy.lookahead for enemy in spawned], [0, 2, 0, 5])
        self.assertIsNotNone(spawned[2].wander_rng)
        self.assertEqual(len(game.maps[1]['enemies']), inactive_count)
        self.assertEqual(len({enemy.cell for enemy in game.enemies}), len(game.enemies))
        for enemy in spawned:
            self.assertGreaterEqual(len(game.maze.astar(game.player.cell, enemy.cell)), 9)

    def test_special_enemy_colors_stay_visible_under_boost_and_survival(self):
        game = self.game
        game.start(level=4)
        predictive = next(enemy for enemy in game.enemies if enemy.predictive)
        ordinary = next(enemy for enemy in game.enemies if enemy.color == RED)
        green = next(enemy for enemy in game.enemies if enemy.color == GREEN)
        yellow = next(enemy for enemy in game.enemies if enemy.color == YELLOW)
        for boost, elapsed, ordinary_color in ((0, 0, RED), (3, 0, (127, 133, 169)), (3, 10, RED)):
            with self.subTest(boost=boost, elapsed=elapsed):
                game.player.boost = boost
                game.level_elapsed = elapsed
                game.draw()
                for enemy, color in ((predictive, PURPLE), (ordinary, ordinary_color), (green, GREEN), (yellow, YELLOW)):
                    x, y = game.center(enemy.position)
                    self.assertEqual(tuple(game.screen.get_at((x, y + 3)))[:3], color)

    def test_test_button_toggles_paths_from_the_main_menu(self):
        game = self.game
        self.assertFalse(game.show_enemy_paths)
        for enabled in (True, False):
            self.click_button('toggle_enemy_paths')

            self.assertEqual(game.state, 'menu')
            self.assertEqual(game.show_enemy_paths, enabled)
            game.start()
            self.assertEqual(game.show_enemy_paths, enabled)
            game.action('menu')

    def test_test_level_starts_from_level_selection_and_replays_after_winning(self):
        game = self.game
        self.click_button('toggle_enemy_paths')
        self.click_button('levels')
        self.click_button('test_level')

        self.assertTrue(game.show_enemy_paths)
        self.assertFalse(game.is_campaign)
        self.assertEqual(len(game.maps), 1)
        red_a, red_b, purple_a, purple_b, green, yellow = game.enemies
        self.assertEqual([enemy.color for enemy in game.enemies], [RED, RED, PURPLE, PURPLE, GREEN, YELLOW])
        self.assertEqual(green.lookahead, 5)
        self.assertIsNotNone(yellow.wander_rng)
        self.assertIs(purple_a.pursuer, red_a)
        self.assertIs(purple_b.pursuer, red_b)
        game.update_hazards(60)
        self.assertFalse(game.survival_active)
        self.assertEqual(len(game.enemies), 6)

        game.keys.clear()
        game.player = Player(game.maze.exit)
        game.update(0)
        self.assertEqual(game.state, 'result')
        self.assertTrue(game.won)
        self.assertEqual(game.scores.records[0]['mode'], 'Тест')

        self.click_button('retry')
        self.assertEqual(game.state, 'playing')
        self.assertFalse(game.is_campaign)
        self.assertEqual(len(game.enemies), 6)
        game.start(level=0)
        self.assertTrue(game.is_campaign)
        self.assertEqual(len(game.enemies), 4)

    def test_test_level_pursues_current_cell_and_flanks_from_each_red_enemy(self):
        game = self.game
        game.start(level=None)
        game.maze = maze_with_passages(*((x, y) for x in range(1, 8) for y in range(1, 8)))
        game.player = Player((2, 3))
        red_a, red_b = Enemy((4, 1), 1.9), Enemy((5, 4), 1.9)
        purple_a = Enemy((1, 5), 1.9, predictive=True, pursuer=red_a)
        purple_b = Enemy((7, 2), 1.9, predictive=True, pursuer=red_b)
        green = Enemy((6, 6), 1.9, lookahead=5)
        game.enemies[:] = [red_a, red_b, purple_a, purple_b, green]
        game.energy.clear()

        keys = defaultdict(bool, {pygame.K_RIGHT: True})
        with patch.object(pygame.key, 'get_pressed', return_value=keys):
            game.update(0)
            self.assertEqual(game.player.target, (3, 3))
            self.assertEqual([enemy.route[-1] for enemy in game.enemies],
                             [(2, 3), (2, 3), (4, 5), (3, 2), (7, 3)])
            for enemy in game.enemies:
                for start, end in zip(enemy.route, enemy.route[1:]):
                    self.assertIn(end, game.maze.neighbors(start))

            game.enemies.remove(red_a)
            purple_a.progress = 0.95
            game.update(0.05)
            intercept = game.maze.predict_player_cell(game.player.cell, game.player.target)
            self.assertEqual(purple_a.route[-1], intercept)

    def test_custom_editor_paints_and_saves_layout_for_play_reload_and_retry(self):
        game = self.game
        self.click_button('custom')
        self.click_button('custom_edit')
        self.assertEqual(game.state, 'editor')
        maze = game.maze
        wall = next((x, y) for y in range(1, maze.height - 1) for x in range(1, maze.width - 1)
                    if not maze.walkable((x, y)) and maze.neighbors((x, y)))
        self.click_button('editor_tool:floor')
        self.click(game.center(wall))
        self.assertTrue(maze.walkable(wall))
        self.click_button('editor_tool:wall')
        self.click(game.center(wall))
        self.assertFalse(maze.walkable(wall))
        self.click_button('editor_tool:floor')
        self.click(game.center(wall))

        old_sword = min(game.swords)
        self.click(game.center(old_sword), button=3)
        self.click_button('editor_tool:swords')
        self.click(game.center(wall))
        self.assertNotIn(old_sword, game.swords)
        self.assertIn(wall, game.swords)

        self.click_button('editor_settings')
        self.click_button('custom_edit')
        self.assertIn(wall, game.swords)
        self.click_button('editor_save')
        self.assertEqual(game.catalog.levels[0]['version'], 3)
        self.click_button('editor_play')
        self.assertEqual(game.state, 'playing')
        original_spawns = [enemy.cell for enemy in game.enemies]
        game.swords.remove(wall)
        game.action('retry')
        self.assertIn(wall, game.swords)
        self.assertEqual([enemy.cell for enemy in game.enemies], original_spawns)

        game.catalog = CustomLevels(game.catalog.path)
        self.assertEqual(game.catalog.warning, '')
        game.load_custom(0)
        self.assertTrue(game.maze.walkable(wall))
        self.assertIn(wall, game.swords)
        self.assertNotIn(old_sword, game.swords)
        self.assertEqual([enemy.cell for enemy in game.enemies], original_spawns)
        self.assertFalse(any(wall in getattr(game, name) for name in ITEM_FIELDS if name != 'swords'))

    def test_custom_editor_keeps_invalid_map_open_for_correction(self):
        game = self.game
        self.click_button('custom')
        self.click_button('custom_edit')
        for cell in game.maze.neighbors(game.maze.start):
            game.edit_custom_cell(game.center(cell), 'wall')

        self.click_button('editor_play')
        self.assertEqual(game.state, 'editor')
        self.assertIn('проход от старта', game.error)
        self.click_button('editor_save')
        self.assertEqual(game.catalog.levels, [])

    def test_draws_both_routes_as_dashes_around_corners_only_when_enabled(self):
        game = self.game
        game.start()
        ordinary_route = [(1, 1), (2, 1), (3, 1), (3, 2), (3, 3)]
        predictive_route = [(1, 5), (2, 5), (3, 5), (3, 6), (3, 7)]
        game.maze = maze_with_passages(*ordinary_route, *predictive_route)
        game.player = Player((3, 3))
        game.enemies[:] = [Enemy(ordinary_route[0], 1.5),
                           Enemy(predictive_route[0], 1.5, predictive=True)]
        for collection in (game.keys, game.coins, game.medkits, game.energy, game.shields, game.swords):
            collection.clear()
        for enemy, route in zip(game.enemies, (ordinary_route, predictive_route)):
            enemy.chase(0.01, game.maze, route[-1], slowed=False)
            self.assertEqual(enemy.route, route)

        for enabled in (False, True):
            game.show_enemy_paths = enabled
            game.draw()
            for row, color in ((1, RED), (5, PURPLE)):
                with self.subTest(enabled=enabled, row=row):
                    start_x, start_y = game.center((2, row))
                    corner_x, corner_y = game.center((3, row))
                    _, next_y = game.center((3, row + 1))
                    horizontal = {tuple(game.screen.get_at((x, start_y)))[:3]
                                  for x in range(start_x, corner_x)}
                    vertical = {tuple(game.screen.get_at((corner_x, y)))[:3]
                                for y in range(corner_y, next_y)}
                    expected = {BG, color} if enabled else {BG}
                    self.assertEqual(horizontal, expected)
                    self.assertEqual(vertical, expected)
                    wall_x, wall_y = game.center((2, row + 1))
                    radius = game.cell_size // 2
                    wall_colors = {tuple(game.screen.get_at((x, y)))[:3]
                                   for x in range(wall_x - radius, wall_x + radius)
                                   for y in range(wall_y - radius, wall_y + radius)}
                    self.assertEqual(wall_colors, {WALL})


if __name__ == '__main__':
    unittest.main()
