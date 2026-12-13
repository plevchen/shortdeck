import random
import unittest
from dataclasses import replace

from game.services.calculations import (
    Action, Game, GameError, InvalidWinnerRanks, Player, act, add_player, allocate_pots,
    buy_in, buy_in_limit, cancel_hand, check_balance, edit_action, hand_view,
    leave_player, rejoin_player, rename_player, reorder_players, replace_actions,
    set_ante, settle_hand, standings, start_hand, undo_hand, initiate_game, is_initiated,
)


def allocate(bets, ranks, *, stacks=None, folded=(), seed=123, final=False):
    return allocate_pots(bets, folded, ranks, stacks if stacks is not None else bets,
                         seed=seed, final=final)


def game_with(*balances):
    # A valid mid-session fixture: the historical bought-in total is the same
    # as the current chips, with no cash-outs.
    total = sum(balances)
    if total % 5000:
        raise ValueError('fixture must have a multiple of 5000 total')
    game = Game(players=tuple(Player(chr(65+i), chr(65+i), balance=b,
                                     bought_in=total if i == 0 else 0)
                              for i, b in enumerate(balances)))
    check_balance(game)
    return game


class PotTests(unittest.TestCase):
    def test_three_nested_pots(self):
        s = allocate({'A': 5000, 'B': 10000, 'C': 20000, 'D': 20000},
                     {'A': 1, 'B': 2, 'C': 3, 'D': 4})
        self.assertEqual([p.amount for p in s.pots], [20000, 15000, 20000])
        self.assertEqual(dict(s.winnings), {'A': 20000, 'B': 15000, 'C': 20000, 'D': 0})

    def test_ties_across_pots(self):
        s = allocate({'A': 5000, 'B': 10000, 'C': 20000, 'D': 20000},
                     {'A': 1, 'B': 1, 'C': 2, 'D': 2})
        self.assertEqual(dict(s.winnings), {'A': 10000, 'B': 25000, 'C': 10000, 'D': 10000})

    def test_rank_one_then_tied_seconds(self):
        s = allocate({'A': 5000, 'B': 10000, 'C': 20000, 'D': 20000},
                     {'A': 1, 'B': 2, 'C': 2, 'D': 3})
        self.assertEqual(dict(s.winnings), {'A': 20000, 'B': 7500, 'C': 27500, 'D': 0})

    def test_folded_chips_count_but_cannot_win(self):
        s = allocate({'A': 5000, 'B': 10000, 'C': 10000}, {'A': 1, 'B': 2}, folded=['C'])
        self.assertEqual(dict(s.winnings), {'A': 15000, 'B': 10000, 'C': 0})

    def test_folded_thresholds_do_not_create_extra_rounding(self):
        s = allocate({'A': 300, 'B': 300, 'C': 100, 'D': 200, 'E': 300},
                     {'A': 1, 'B': 1}, folded=['C', 'D', 'E'],
                     stacks={'A': 1000, 'B': 2000, 'C': 1000, 'D': 1000, 'E': 1000})
        self.assertEqual(len(s.pots), 1)
        self.assertEqual(dict(s.winnings), {'A': 600, 'B': 600, 'C': 0, 'D': 0, 'E': 0})

    def test_uncalled_bet_refund(self):
        s = allocate({'A': 3000, 'B': 5000, 'C': 12000}, {'A': 1, 'B': 2, 'C': 3})
        self.assertEqual(dict(s.winnings), {'A': 9000, 'B': 4000, 'C': 0})
        self.assertEqual(dict(s.refunds), {'A': 0, 'B': 0, 'C': 7000})
        self.assertEqual(s.pots[-1].kind, 'uncalled')

    def test_odd_chip_goes_to_smaller_starting_stack(self):
        s = allocate(dict.fromkeys('ABC', 100), {'A': 1, 'B': 1, 'C': 2},
                     stacks={'A': 2000, 'B': 1000, 'C': 5000})
        self.assertEqual(dict(s.winnings), {'A': 100, 'B': 200, 'C': 0})

    def test_multiple_odd_chips_go_to_distinct_players(self):
        s = allocate(dict.fromkeys('ABCDE', 100), {'A': 1, 'B': 1, 'C': 1, 'D': 2, 'E': 3},
                     stacks={'A': 3000, 'B': 2000, 'C': 1000, 'D': 1000, 'E': 1000})
        self.assertEqual(dict(s.winnings), {'A': 100, 'B': 200, 'C': 200, 'D': 0, 'E': 0})

    def test_random_tie_break_reproducible_and_not_fixed(self):
        bets = dict.fromkeys('ABC', 100)
        ranks = {'A': 1, 'B': 1}
        results = {allocate(bets, ranks, seed=i).winnings for i in range(30)}
        self.assertEqual(len(results), 2)
        self.assertEqual(allocate(bets, ranks, seed=7), allocate(bets, ranks, seed=7))
        self.assertEqual(allocate(bets, ranks, seed=7),
                         allocate(dict(reversed(list(bets.items()))), ranks, seed=7))

    def test_missing_rank_in_contested_side_pot(self):
        from game.services.calculations import MissingWinnerRank
        with self.assertRaises(MissingWinnerRank) as caught:
            allocate({'A': 100, 'B': 200, 'C': 200}, {'A': 1})
        self.assertEqual(set(caught.exception.eligible), {'B', 'C'})
        self.assertIn('winner rank', str(caught.exception))

    def test_missing_rank_excludes_folded_and_short_stack(self):
        from game.services.calculations import MissingWinnerRank
        with self.assertRaises(MissingWinnerRank) as caught:
            allocate({'A': 100, 'B': 4800, 'C': 100, 'D': 4800, 'E': 3700},
                     {'E': 1}, folded=['A', 'C'])
        self.assertEqual(set(caught.exception.eligible), {'B', 'D'})

    def test_single_eligible_player_auto_wins(self):
        s = allocate(dict.fromkeys('ABC', 1000), {}, folded=['B', 'C'])
        self.assertEqual(dict(s.winnings)['A'], 3000)

    def test_rank_sequence_gaps(self):
        bets = dict.fromkeys('ABCD', 100)
        for ranks, message in [
            ({'A': 2}, 'Please provide winner rank 1.'),
            ({'A': 3}, 'Please provide winner ranks 1 and 2.'),
            ({'A': 1, 'B': 3}, 'Please provide winner rank 2.'),
            ({'A': 2, 'B': 3}, 'Please provide winner rank 1.'),
        ]:
            with self.subTest(ranks=ranks), self.assertRaises(InvalidWinnerRanks) as caught:
                allocate(bets, ranks, folded=['D'])
            self.assertEqual(str(caught.exception), message)
            self.assertEqual(set(caught.exception.eligible), set('ABC') - set(ranks))
            self.assertFalse(caught.exception.invalid)

    def test_rank_sequence_ties_and_blank_losers(self):
        bets = dict.fromkeys('ABCD', 100)
        for ranks in ({'A': 1}, {'A': 1, 'B': 1}, {'A': 1, 'B': 1, 'C': 2}):
            with self.subTest(ranks=ranks):
                s = allocate(bets, ranks)
                self.assertEqual(sum(dict(s.winnings).values()), 400)
                self.assertEqual(dict(s.winnings)['D'], 0)

    def test_rank_sequence_requires_correction_when_no_blank_fields(self):
        with self.assertRaises(InvalidWinnerRanks) as caught:
            allocate(dict.fromkeys('ABC', 100), {'A': 1, 'B': 3, 'C': 3})
        self.assertEqual(set(caught.exception.invalid), {'B', 'C'})
        self.assertFalse(caught.exception.eligible)
        self.assertIn('Correct the entered ranks.', str(caught.exception))

    def test_out_of_range_rank(self):
        with self.assertRaises(InvalidWinnerRanks) as caught:
            allocate(dict.fromkeys('ABC', 100), {'A': 999999999})
        self.assertEqual(caught.exception.invalid, ('A',))

    def test_rank_sequence_in_final_round(self):
        with self.assertRaisesRegex(InvalidWinnerRanks, 'Please provide winner rank 1'):
            allocate(dict.fromkeys('ABC', 100), {'A': 2}, final=True)

    def test_invalid_pot_inputs(self):
        cases = [({'A': 50, 'B': 100}, {'A': 1}, {}),
                 ({'A': 100, 'B': 100}, {'A': 0}, {}),
                 ({'A': 100, 'B': 100}, {'A': True}, {}),
                 ({'A': 100, 'B': 100}, {'X': 1}, {}),
                 ({'A': 100, 'B': 100}, {'A': 1}, {'folded': ['A']}),
                 ({'A': 100, 'B': 100}, {'A': 1}, {'stacks': {'A': 0, 'B': 100}}),
                 ({'A': 100, 'B': 200, 'C': 200}, {'A': 1}, {'folded': ['B', 'C']})]
        for bets, ranks, kwargs in cases:
            with self.subTest(bets=bets, ranks=ranks, kwargs=kwargs):
                with self.assertRaises(GameError):
                    allocate(bets, ranks, **kwargs)

    def test_final_example_smallest_contributor_wins_everything(self):
        s = allocate({'A': 3100, 'B': 2200, 'D': 100}, {'D': 1},
                     stacks={'A': 13100, 'B': 7200, 'D': 20100}, final=True)
        self.assertEqual(dict(s.winnings), {'A': 0, 'B': 0, 'D': 5400})
        self.assertEqual(s.pots[0].kind, 'final')

    def test_final_tie(self):
        s = allocate({'A': 3100, 'B': 2200, 'D': 100}, {'D': 1, 'B': 1},
                     stacks={'A': 13100, 'B': 7200, 'D': 20100}, final=True)
        self.assertEqual(dict(s.winnings), {'A': 0, 'B': 2700, 'D': 2700})

    def test_randomized_conservation_and_eligibility(self):
        rng = random.Random(42)
        for trial in range(2000):
            ids = [str(i) for i in range(rng.randint(2, 12))]
            bets = {p: 100*rng.randint(1, 100) for p in ids}
            stacks = {p: bets[p]+100*rng.randint(0, 100) for p in ids}
            # Keep the largest contributor live, so every contested layer
            # has an eligible player. Other participants can fold arbitrarily.
            biggest = max(bets, key=bets.get)
            folded = {p for p in ids if p != biggest and rng.random() < .3}
            ranks = {p: rng.randint(1, 4) for p in ids if p not in folded}
            dense = {rank: i for i, rank in enumerate(sorted(set(ranks.values())), 1)}
            ranks = {p: dense[rank] for p, rank in ranks.items()}
            s = allocate(bets, ranks, stacks=stacks, folded=folded, seed=trial)
            self.assertEqual(sum(dict(s.winnings).values())+sum(dict(s.refunds).values()), sum(bets.values()))
            for pot in s.pots:
                self.assertEqual(sum(v for _, v in pot.awards), pot.amount)
                if pot.kind != 'uncalled':
                    winners = {p for p, _ in pot.awards}
                    best = min(ranks[p] for p in pot.eligible)
                    self.assertEqual(winners, {p for p in pot.eligible if ranks[p] == best})
                self.assertTrue(all(v >= 0 and v % 100 == 0 for _, v in pot.awards))
            self.assertTrue(all(dict(s.winnings)[p] == 0 for p in folded))


class GameTests(unittest.TestCase):
    def test_buy_in_cap_and_retained_stack(self):
        g = game_with(121000, 4000)
        g = add_player(g, 'C', 'Carol')
        self.assertEqual(buy_in_limit(g, 'C'), 120000)
        with self.assertRaisesRegex(GameError, '120,000'):
            buy_in(g, 'C', 125000)
        with self.assertRaises(GameError):
            buy_in(g, 'C', 5100)
        g = buy_in(g, 'C', 120000)
        g = leave_player(g, 'C')
        c = g.players[2]
        self.assertEqual((c.active, c.balance, c.cashed_out, c.net), (False, 120000, 0, 0))
        g = rejoin_player(g, 'C')
        self.assertEqual(g.players[2].balance, 120000)
        self.assertEqual(buy_in_limit(g, 'C'), 0)
        with self.assertRaises(GameError):
            buy_in(g, 'C', 5000)
        check_balance(g)

    def test_opening_buyin_and_excludes_own_stack(self):
        g = add_player(Game(), 'A', 'Alice')
        self.assertIsNone(buy_in_limit(g, 'A'))
        g = buy_in(g, 'A', 20000)
        g = add_player(g, 'B', 'Bob')
        self.assertEqual(buy_in_limit(g, 'B'), 20000)
        self.assertEqual(buy_in_limit(g, 'A'), 0)
        g = buy_in(g, 'B', 10000)
        self.assertEqual(buy_in_limit(g, 'A'), 0)

    def test_ante_call_raise_fold(self):
        g = start_hand(game_with(10000, 10000, 10000))
        self.assertEqual(hand_view(g).pot, 300)
        g = act(g, Action('raise_to', 'A', 1000))
        self.assertEqual(hand_view(g).to_call('B'), 1000)
        g = act(g, Action('call', 'B'))
        g = act(g, Action('fold', 'C'))
        g, r = settle_hand(g, {'B': 1}, seed=1)
        self.assertEqual([p.balance for p in g.players], [8900, 11200, 9900])
        self.assertEqual(g.hands_played, 1)
        self.assertEqual(sum(p.amount for p in r.settlement.pots), 2300)

    def test_raise_to_is_total_not_increment(self):
        g = start_hand(game_with(10000, 10000))
        g = act(g, Action('raise_to', 'A', 1000))
        g = act(g, Action('raise_to', 'B', 2000))
        g = act(g, Action('raise_to', 'A', 3000))
        self.assertEqual(hand_view(g).contributions, {'A': 3100, 'B': 2100})
        self.assertEqual(hand_view(g).to_call('B'), 1000)

    def test_minimum_raise_uses_ante_and_last_full_increment(self):
        g = start_hand(set_ante(game_with(10000, 10000, 10000), 300))
        self.assertEqual(hand_view(g).min_raise_to, 300)
        with self.assertRaisesRegex(GameError, 'Minimum raise-to amount is 300'):
            act(g, Action('raise_to', 'A', 100))
        g = act(g, Action('raise_to', 'A', 1000))
        self.assertEqual(hand_view(g).min_raise_to, 2000)
        with self.assertRaisesRegex(GameError, 'Minimum raise-to amount is 2,000'):
            act(g, Action('raise_to', 'B', 1100))
        g = act(g, Action('raise_to', 'B', 2500))
        self.assertEqual(hand_view(g).last_full_raise, 1500)
        self.assertEqual(hand_view(g).min_raise_to, 4000)
        g = act(g, Action('raise_to', 'C', 4000))
        self.assertEqual(hand_view(g).min_raise_to, 5500)
        g = act(act(g, Action('call', 'A')), Action('call', 'B'))
        g = act(g, Action('next_street'))
        self.assertEqual(hand_view(g).min_raise_to, 300)
        self.assertTrue(hand_view(g).raise_reopened('A'))

    def test_short_all_in_preserves_full_increment_and_raise_rights(self):
        g = start_hand(game_with(10000, 1500, 10000, 3500))
        g = act(g, Action('raise_to', 'A', 1000))
        g = act(g, Action('all_in', 'B'))  # 1,400, short increment of 400.
        view = hand_view(g)
        self.assertEqual(view.last_full_raise, 1000)
        self.assertEqual(view.min_raise_to, 2400)
        self.assertFalse(view.raise_reopened('A'))
        self.assertTrue(view.raise_reopened('C'))
        with self.assertRaisesRegex(GameError, 'not reopened'):
            act(g, Action('raise_to', 'A', 2400))
        with self.assertRaisesRegex(GameError, 'Minimum raise-to amount is 2,400'):
            act(g, Action('raise_to', 'C', 1500))
        g = act(g, Action('raise_to', 'C', 2400))
        self.assertTrue(hand_view(g).raise_reopened('A'))
        self.assertEqual(hand_view(g).min_raise_to, 3400)

    def test_cumulative_short_all_ins_reopen_betting(self):
        g = start_hand(game_with(10000, 1500, 2100, 11400))
        g = act(g, Action('raise_to', 'A', 1000))
        g = act(g, Action('all_in', 'B'))
        g = act(g, Action('all_in', 'C'))  # 2,000; cumulative increase 1,000.
        view = hand_view(g)
        self.assertTrue(view.raise_reopened('A'))
        self.assertEqual(view.min_raise_to, 3000)
        g = act(g, Action('raise_to', 'A', 3000))
        self.assertEqual(hand_view(g).last_full_raise, 1000)

    def test_effective_max_short_raise_preserves_larger_stack(self):
        g = start_hand(game_with(1500, 8500))
        g = act(g, Action('raise_to', 'A', 1000))
        view = hand_view(g)
        self.assertEqual(view.min_raise_to, 2000)
        self.assertEqual(view.effective_max_raise_to('B'), 1400)
        with self.assertRaisesRegex(GameError, 'Minimum raise-to amount is 2,000'):
            act(g, Action('raise_to', 'B', 1100))
        with self.assertRaisesRegex(GameError, 'Maximum raise-to amount is 1,400'):
            act(g, Action('all_in', 'B'))
        g = act(g, Action('raise_to', 'B', 1400))  # Capped All-in shortcut.
        view = hand_view(g)
        self.assertEqual(view.remaining['B'], 7000)
        self.assertEqual(view.min_raise_to, 2400)
        self.assertEqual(view.to_call('A'), 400)
        g = act(g, Action('call', 'A'))
        self.assertEqual(hand_view(g).remaining['A'], 0)
        g, _ = settle_hand(g, {'B': 1}, seed=1)
        self.assertEqual([p.balance for p in g.players], [0, 10000])

    def test_effective_max_ignores_folded_and_departed_players(self):
        g = leave_player(game_with(13000, 10000, 2000, 20000), 'D')
        g = start_hand(g)
        self.assertEqual(hand_view(g).effective_max_raise_to('A'), 9900)
        g = act(g, Action('fold', 'B'))
        self.assertEqual(hand_view(g).effective_max_raise_to('A'), 1900)
        with self.assertRaisesRegex(GameError, 'Maximum raise-to amount is 1,900'):
            act(g, Action('raise_to', 'A', 2000))
        g = act(g, Action('raise_to', 'A', 1900))
        self.assertEqual(hand_view(g).effective_max_raise_to('C'), 1900)
        self.assertEqual(hand_view(g).to_call('C'), 1900)

    def test_edit_rejects_new_minimum_violation(self):
        g = start_hand(game_with(10000, 10000))
        g = act(g, Action('raise_to', 'A', 1000))
        g = act(g, Action('raise_to', 'B', 2000))
        with self.assertRaisesRegex(GameError, 'Minimum raise-to amount is 2,400'):
            edit_action(g, 0, Action('raise_to', 'A', 1200))
        self.assertEqual(hand_view(g).current_bet, 2000)

    def test_all_in_short_call(self):
        g = start_hand(game_with(5000, 15000, 15000))
        g = act(g, Action('raise_to', 'B', 10000))
        g = act(g, Action('call', 'A'))
        g = act(g, Action('call', 'C'))
        self.assertEqual(hand_view(g).remaining['A'], 0)
        g, r = settle_hand(g, {'A': 1, 'B': 2}, seed=1)
        self.assertEqual([p.balance for p in g.players], [15000, 15100, 4900])
        self.assertEqual([p.amount for p in r.settlement.pots], [15000, 10200])

    def test_explicit_all_in_and_no_opponent_raise(self):
        g = start_hand(game_with(5000, 10000))
        g = act(g, Action('all_in', 'A'))
        self.assertEqual(hand_view(g).remaining['A'], 0)
        self.assertEqual(hand_view(g).current_bet, 4900)
        with self.assertRaisesRegex(GameError, 'No opponent'):
            act(g, Action('all_in', 'B'))
        g = act(g, Action('call', 'B'))
        g, _ = settle_hand(g, {'B': 1}, seed=4)
        self.assertEqual([p.balance for p in g.players], [0, 15000])

    def test_final_requires_two_nonzero_remainders(self):
        with self.assertRaises(GameError):
            start_hand(game_with(5000, 10000), final=True)

    def test_short_ante(self):
        g = start_hand(set_ante(game_with(100, 9900), 200))
        self.assertEqual(hand_view(g).contributions, {'A': 100, 'B': 200})
        g, r = settle_hand(g, {'A': 1}, seed=1)
        self.assertEqual([p.balance for p in g.players], [200, 9800])
        self.assertEqual(dict(r.settlement.refunds)['B'], 100)

    def test_multiple_streets(self):
        g = start_hand(game_with(10000, 10000))
        g = act(g, Action('raise_to', 'A', 1000))
        with self.assertRaisesRegex(GameError, 'Outstanding'):
            act(g, Action('next_street'))
        g = act(g, Action('call', 'B'))
        g = act(g, Action('next_street'))
        self.assertEqual(hand_view(g).current_bet, 0)
        self.assertEqual(hand_view(g).pot, 2200)
        g = act(g, Action('raise_to', 'B', 500))
        g = act(g, Action('call', 'A'))
        self.assertEqual(hand_view(g).contributions, {'A': 1600, 'B': 1600})

    def test_reject_overbet_and_unresolved_call(self):
        g = start_hand(game_with(5000, 5000))
        with self.assertRaisesRegex(GameError, '4,900'):
            act(g, Action('raise_to', 'A', 5000))
        g = act(g, Action('raise_to', 'A', 1000))
        with self.assertRaisesRegex(GameError, 'Outstanding'):
            settle_hand(g, {'A': 1}, seed=1)
        with self.assertRaises(GameError):
            act(g, Action('check', 'B'))
        with self.assertRaises(GameError):
            act(g, Action('raise_to', 'B', 500))

    def test_fold_last_player_automatic_and_refund(self):
        g = start_hand(game_with(5000, 5000))
        g = act(g, Action('raise_to', 'A', 1000))
        g = act(g, Action('fold', 'B'))
        g, r = settle_hand(g, {}, seed=1)
        self.assertEqual([p.balance for p in g.players], [5100, 4900])
        self.assertEqual(dict(r.settlement.refunds)['A'], 1000)

    def test_edit_replays_later_calls_and_preserves_original(self):
        g = start_hand(game_with(10000, 10000))
        g = act(g, Action('raise_to', 'A', 1000))
        g = act(g, Action('call', 'B'))
        edited = edit_action(g, 0, Action('raise_to', 'A', 2000))
        self.assertEqual(hand_view(edited).contributions, {'A': 2100, 'B': 2100})
        self.assertEqual(hand_view(g).contributions, {'A': 1100, 'B': 1100})
        after, receipt = settle_hand(edited, {'A': 1}, seed=5)
        self.assertEqual(undo_hand(after, receipt), edited)
        with self.assertRaises(GameError):
            undo_hand(set_ante(after, 200), receipt)
        self.assertEqual(cancel_hand(edited).players, g.players)

    def test_edit_invalid_dependent_action(self):
        g = start_hand(game_with(5000, 5000))
        g = replace_actions(g, [Action('raise_to', 'A', 1000), Action('raise_to', 'B', 2000)])
        with self.assertRaises(GameError):
            edit_action(g, 0, Action('raise_to', 'A', 3000))
        self.assertEqual(hand_view(g).current_bet, 2000)

    def test_final_round_in_full_session(self):
        # Original example has 55,400 chips. A historical 4,600 cash-out
        # reconciles it with 60,000 total buy-ins.
        g = Game(players=(Player('A', 'A', 13100, 60000), Player('B', 'B', 7200),
                          Player('C', 'C', 15000), Player('D', 'D', 20100),
                          Player('E', 'E', 0, cashed_out=4600, active=False)))
        check_balance(g)
        g = start_hand(g, final=True)
        self.assertEqual(hand_view(g).contributions, {'A': 3100, 'B': 2200, 'D': 100, 'E': 4600})
        with self.assertRaises(GameError):
            act(g, Action('call', 'A'))
        g, r = settle_hand(g, {'D': 1}, seed=9)
        self.assertEqual([p.balance for p in g.players], [10000, 5000, 15000, 30000, 0])
        self.assertEqual(g.players[-1].cashed_out, 0)
        check_balance(g)

    def test_departed_final_round_screenshot(self):
        g = Game(players=(Player('A','A',14900,40000),
                          Player('B','B',15900,15000),
                          Player('C','C',18500,5000),
                          Player('D','D',19900,15000),
                          Player('E','E',10800,5000)))
        g = leave_player(g, 'C')
        normal = start_hand(g)
        self.assertNotIn('C', hand_view(normal).live)
        opened = start_hand(g, final=True)
        self.assertEqual(hand_view(opened).contributions,
                         {'A':4900,'B':900,'C':3500,'D':4900,'E':800})
        self.assertEqual(hand_view(opened).pot,15000)
        self.assertEqual(cancel_hand(opened), g)
        for winner in ('A','C'):
            with self.subTest(winner=winner):
                after, receipt = settle_hand(opened, {winner:1}, seed=1)
                departed = after.players[2]
                self.assertEqual(departed.balance,30000 if winner == 'C' else 15000)
                self.assertFalse(departed.active)
                self.assertEqual(departed.cashed_out,0)
                self.assertEqual(departed.net,25000 if winner == 'C' else 10000)
                self.assertEqual(sum(p.net for p in after.players),0)
                self.assertEqual(undo_hand(after,receipt),opened)
                check_balance(after)
        after, receipt = settle_hand(opened, {'A':1,'C':1}, seed=1)
        self.assertEqual(after.players[2].balance,22500)
        check_balance(after)

    def test_departed_only_final_and_exact_multiple_excluded(self):
        g = game_with(6500,3500,5000)
        g = leave_player(leave_player(leave_player(g,'A'),'B'),'C')
        opened = start_hand(g, final=True)
        self.assertEqual(hand_view(opened).contributions,{'A':1500,'B':3500})
        after, _ = settle_hand(opened, {'B':1}, seed=1)
        self.assertEqual([p.balance for p in after.players],[5000,5000,5000])
        check_balance(after)

    def test_mutations_blocked_mid_hand(self):
        g = start_hand(game_with(5000, 5000))
        for change in [lambda: buy_in(g, 'A', 5000), lambda: add_player(g, 'C', 'C'),
                       lambda: leave_player(g, 'A'), lambda: set_ante(g, 200),
                       lambda: reorder_players(g, ['B', 'A'])]:
            with self.assertRaises(GameError):
                change()

    def test_rename_reorder_and_standings(self):
        g = game_with(5000, 5000)
        g = rename_player(g, 'B', 'Bob')
        g = reorder_players(g, ['B', 'A'])
        g = start_hand(g)
        row = standings(g)[0]
        self.assertEqual((row['name'], row['balance'], row['committed']), ('Bob', 4900, 100))
        self.assertEqual(sum(r['net'] for r in standings(g)), 0)

    def test_corrupted_game_fails_balance_check(self):
        g = game_with(5000, 5000)
        with self.assertRaisesRegex(GameError, 'Chip conservation'):
            check_balance(replace(g, players=(replace(g.players[0], balance=5100), g.players[1])))

    def test_randomized_sessions(self):
        rng = random.Random(888)
        for _ in range(100):
            g = game_with(10000, 10000, 10000, 10000)
            for i in range(20):
                live = [p.id for p in g.players if p.balance > 0 and p.active]
                if len(live) < 2:
                    break
                g = start_hand(g)
                v = hand_view(g)
                can_bet = [p for p in live if v.remaining[p] > 0]
                if len(can_bet) >= 2:
                    bettor = rng.choice(can_bet)
                    bet = rng.randint(1, v.effective_max_raise_to(bettor)//100)*100
                    g = act(g, Action('raise_to', bettor, bet))
                    for p in can_bet:
                        if p != bettor:
                            g = act(g, Action('call', p))
                ranks = {p: rng.randint(1, 3) for p in live}
                dense = {rank: i for i, rank in enumerate(sorted(set(ranks.values())), 1)}
                ranks = {p: dense[rank] for p, rank in ranks.items()}
                g, _ = settle_hand(g, ranks, seed=i)
                check_balance(g)
                self.assertEqual(sum(p.balance for p in g.players), 40000)


if __name__ == '__main__':
    unittest.main()


class InitiationTests(unittest.TestCase):
    def test_starting_stacks_and_configured_ante(self):
        draft = Game(ante=300)
        for pid in ('A', 'B', 'C'):
            draft = add_player(draft, pid, pid)
        self.assertFalse(is_initiated(draft))
        g = initiate_game(draft)
        self.assertTrue(is_initiated(g))
        self.assertEqual(g.ante, 300)
        self.assertEqual(g.hands_played, 0)
        self.assertIsNone(g.hand)
        self.assertEqual([p.balance for p in g.players], [5000]*3)
        self.assertEqual([p.bought_in for p in g.players], [5000]*3)
        self.assertEqual([p.net for p in g.players], [0]*3)
        self.assertEqual([p.balance for p in draft.players], [0]*3)
        check_balance(g)
        self.assertEqual(hand_view(start_hand(g)).pot, 900)

    def test_requires_two_active_players(self):
        g = add_player(Game(), 'A', 'Alice')
        with self.assertRaises(GameError):
            initiate_game(g)
        g = leave_player(add_player(g, 'B', 'Bob'), 'B')
        with self.assertRaises(GameError):
            initiate_game(g)
        g = add_player(g, 'C', 'Carol')
        self.assertEqual([p.balance for p in initiate_game(g).players], [5000,0,5000])

    def test_cannot_initiate_twice_even_after_cashout(self):
        g = initiate_game(add_player(add_player(Game(), 'A', 'Alice'), 'B', 'Bob'))
        with self.assertRaises(GameError):
            initiate_game(g)
        g = leave_player(leave_player(g,'A'),'B')
        self.assertTrue(is_initiated(g))
        with self.assertRaises(GameError):
            initiate_game(g)


class FinalPaymentsTests(unittest.TestCase):
    @staticmethod
    def game_from_nets(nets, departed=()):
        players = []
        for pid, net in nets.items():
            bought = max(5000, ((max(0, -net) + 4999) // 5000) * 5000)
            balance = bought + net
            players.append(Player(pid, pid, balance=0 if pid in departed else balance,
                                  bought_in=bought, cashed_out=balance if pid in departed else 0,
                                  active=pid not in departed))
        return Game(players=tuple(players))

    def test_largest_loser_pays_one_winner_when_possible(self):
        from game.services.calculations import settlement_payments
        g = self.game_from_nets({'A': -7300, 'B': 4100, 'C': 12500,
                                 'D': -6000, 'E': -3300}, departed=('C',))
        self.assertEqual(settlement_payments(g), {
            'A': (('C', 7300),), 'B': (), 'C': (),
            'D': (('C', 5200), ('B', 800)), 'E': (('B', 3300),),
        })

    def test_split_when_largest_credit_is_too_small(self):
        from game.services.calculations import settlement_payments
        g = self.game_from_nets({'A': -7300, 'B': 4100, 'C': 1000,
                                 'D': 5500, 'E': -3300})
        self.assertEqual(settlement_payments(g)['A'], (('D', 5500), ('B', 1800)))
        self.assertEqual(settlement_payments(g)['E'], (('B', 2300), ('C', 1000)))

    def test_resort_remaining_credits_and_ties(self):
        from game.services.calculations import settlement_payments
        g = self.game_from_nets({'A': -6000, 'B': -5000, 'C': -4000,
                                 'D': 9000, 'E': 6000, 'F': 0})
        self.assertEqual(settlement_payments(g), {
            'A': (('D', 6000),), 'B': (('E', 5000),),
            'C': (('D', 3000), ('E', 1000)), 'D': (), 'E': (), 'F': (),
        })
        g = self.game_from_nets({'A': -5000, 'B': -5000, 'C': 5000, 'D': 5000})
        self.assertEqual(settlement_payments(g)['A'], (('C', 5000),))
        self.assertEqual(settlement_payments(g)['B'], (('D', 5000),))

    def test_zero_and_invalid_open_hand(self):
        from game.services.calculations import settlement_payments
        g = self.game_from_nets({'A': 0, 'B': 0})
        self.assertEqual(settlement_payments(g), {'A': (), 'B': ()})
        with self.assertRaises(GameError):
            settlement_payments(start_hand(g))
        with self.assertRaises(GameError):
            settlement_payments(self.game_from_nets({'A': -100, 'B': 200}))

    def test_randomized_payment_conservation(self):
        from game.services.calculations import settlement_payments
        rng = random.Random(4832)
        for _ in range(1000):
            n = rng.randrange(2, 20)
            nets = {str(i): rng.randrange(-100, 101) * 100 for i in range(n - 1)}
            nets[str(n - 1)] = -sum(nets.values())
            g = self.game_from_nets(nets)
            payments = settlement_payments(g)
            received = dict.fromkeys(nets, 0)
            for pid, outgoing in payments.items():
                self.assertEqual(sum(v for _, v in outgoing), max(0, -nets[pid]))
                self.assertEqual(len(outgoing), len({q for q, _ in outgoing}))
                for q, v in outgoing:
                    self.assertGreater(nets[q], 0)
                    self.assertGreater(v, 0)
                    self.assertEqual(v % 100, 0)
                    received[q] += v
            self.assertEqual(received, {pid: max(0, net) for pid, net in nets.items()})
            self.assertEqual(payments, settlement_payments(g))


class DraftRemovalTests(unittest.TestCase):
    def test_remove_and_readd_before_initiation(self):
        from game.services.calculations import remove_draft_player
        g = add_player(add_player(add_player(Game(), 'A', 'A'), 'B', 'B'), 'C', 'C')
        result = remove_draft_player(g, 'B')
        self.assertEqual([p.id for p in result.players], ['A', 'C'])
        self.assertEqual(len(g.players), 3)
        result = add_player(result, 'D', 'B')
        self.assertEqual(hand_view(start_hand(initiate_game(result))).pot, 300)

    def test_reject_unknown_or_funded_player(self):
        from game.services.calculations import remove_draft_player
        g = add_player(add_player(Game(), 'A', 'A'), 'B', 'B')
        with self.assertRaises(GameError):
            remove_draft_player(g, 'missing')
        funded = initiate_game(g)
        with self.assertRaises(GameError):
            remove_draft_player(funded, 'A')
        with self.assertRaises(GameError):
            remove_draft_player(start_hand(funded), 'A')


class ConfigurableBuyInTests(unittest.TestCase):
    def test_custom_setup_and_final_round(self):
        from game.services.calculations import set_buy_in_unit, final_remainder
        g = set_buy_in_unit(Game(), 10000)
        g = set_ante(g, 300)
        for pid in ('A', 'B'):
            g = add_player(g, pid, pid)
        g = initiate_game(g)
        self.assertEqual([p.balance for p in g.players], [10000, 10000])
        opened = start_hand(g)
        self.assertEqual(hand_view(opened).pot, 600)
        self.assertEqual(list(hand_view(opened).remaining.values()), [9700, 9700])
        after, receipt = settle_hand(opened, {'A': 1}, seed=1)
        self.assertEqual([p.balance for p in after.players], [10300, 9700])
        self.assertEqual(buy_in_limit(after, 'B'), 0)
        with self.assertRaises(GameError):
            set_buy_in_unit(after, 5000)
        after = leave_player(after, 'B')
        self.assertEqual(final_remainder(after.players[1], after.buy_in_unit), 9700)
        final = start_hand(after, final=True)
        self.assertEqual(hand_view(final).contributions, {'A': 300, 'B': 9700})
        settled, receipt = settle_hand(final, {'B': 1}, seed=1)
        self.assertEqual([p.balance for p in settled.players], [10000, 10000])
        self.assertEqual(settled.players[1].cashed_out, 0)
        check_balance(settled)

    def test_custom_buy_in_limit_and_validation(self):
        from game.services.calculations import set_buy_in_unit
        for chips in (0, -100, 155, True):
            with self.assertRaises(GameError):
                set_buy_in_unit(Game(), chips)
        g = Game(players=(Player('A', 'A', 23000, 30000),
                          Player('B', 'B', 0, 0), Player('C', 'C', 7000, 0)),
                 buy_in_unit=10000)
        check_balance(g)
        self.assertEqual(buy_in_limit(g, 'B'), 20000)
        for chips in (5000, 30000):
            with self.assertRaises(GameError):
                buy_in(g, 'B', chips)
        self.assertEqual(buy_in(g, 'B', 20000).players[1].balance, 20000)
