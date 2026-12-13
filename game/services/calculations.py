"""PokerChips: immutable, standard-library-only calculation engine.

Balances are integer chip amounts. No database, I/O or global random state.
The operator supplies a settlement seed; save it with the completed hand.
"""
from dataclasses import dataclass, replace
from random import Random
from typing import Mapping, Iterable

CHIP = 100
BUY_IN_UNIT = 5_000
DEFAULT_CONVERSION_RATE = 10


class GameError(ValueError):
    """Invalid operator input or game state."""


class MissingWinnerRank(GameError):
    """A contested pot has no ranked eligible player."""

    def __init__(self, eligible):
        super().__init__("Enter at least one winner rank for each contested pot.")
        self.eligible = tuple(eligible)


class InvalidWinnerRanks(GameError):
    """Missing ranks or ranks outside the possible range."""

    def __init__(self, message, *, eligible=(), invalid=()):
        super().__init__(message)
        self.eligible = tuple(sorted(eligible))
        self.invalid = tuple(sorted(invalid))


def validate_winner_ranks(ranks: Mapping[str, int], eligible: set[str]) -> None:
    """Use dense ranks (1, 1, 2), allowing unranked losing players."""
    require(set(ranks) <= eligible, "Ranks must belong to non-folded participants.")
    require(all(type(r) is int and r > 0 for r in ranks.values()),
            "Ranks must be positive integers.")
    if not ranks:
        return  # The existing per-pot validation handles missing winners.
    invalid = {p for p, rank in ranks.items() if rank > len(eligible)}
    if invalid:
        raise InvalidWinnerRanks(
            f"Winner ranks must be between 1 and {len(eligible)}.", invalid=invalid)
    entered = set(ranks.values())
    missing = sorted(set(range(1, max(entered) + 1)) - entered)
    if not missing:
        return
    blank = eligible - set(ranks)
    if len(missing) == 1:
        message = f"Please provide winner rank {missing[0]}."
    else:
        numbers = ', '.join(map(str, missing[:-1])) + f' and {missing[-1]}'
        message = f"Please provide winner ranks {numbers}."
    # Normally highlight only blank fields. If there are too few blanks,
    # mark the higher ranks as well so an existing entry can be corrected.
    invalid = set()
    if len(blank) < len(missing):
        invalid = {p for p, rank in ranks.items() if rank > missing[0]}
        message += " Correct the entered ranks."
    raise InvalidWinnerRanks(message, eligible=blank, invalid=invalid)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise GameError(message)


def amount(value: int, unit: int = CHIP, *, positive: bool = False) -> None:
    require(type(value) is int and value >= (unit if positive else 0)
            and value % unit == 0,
            f"Amount must be a {'positive' if positive else 'nonnegative'} multiple of {unit:,}.")


@dataclass(frozen=True)
class Player:
    id: str
    name: str
    balance: int = 0  # settled stack (before any open hand)
    bought_in: int = 0
    cashed_out: int = 0  # legacy saved sessions only; new departures retain balance
    active: bool = True

    @property
    def net(self) -> int:
        return self.balance + self.cashed_out - self.bought_in


@dataclass(frozen=True)
class Action:
    kind: str  # fold, check, call, raise_to, all_in, next_street
    player: str | None = None
    value: int | None = None  # raise_to = TOTAL commitment on current street


@dataclass(frozen=True)
class Hand:
    final: bool = False
    actions: tuple[Action, ...] = ()
    include_departed: bool = False  # legacy final receipts keep their original rules


@dataclass(frozen=True)
class Game:
    players: tuple[Player, ...] = ()  # seating order
    ante: int = 100
    hands_played: int = 0
    hand: Hand | None = None
    buy_in_unit: int = BUY_IN_UNIT
    conversion_rate: int = DEFAULT_CONVERSION_RATE  # chips per settlement unit


@dataclass(frozen=True)
class HandView:
    # All mappings are fresh derived copies, never stored in Game.
    remaining: dict[str, int]
    contributions: dict[str, int]
    street_bets: dict[str, int]
    folded: frozenset[str]
    street: int
    last_full_raise: int
    acted: frozenset[str]

    @property
    def pot(self) -> int:
        return sum(self.contributions.values())

    @property
    def live(self) -> frozenset[str]:
        return frozenset(self.remaining) - self.folded

    @property
    def current_bet(self) -> int:
        return max(self.street_bets.values(), default=0)

    def to_call(self, player: str) -> int:
        require(player in self.live, "Player is not in the hand.")
        return min(self.remaining[player], self.current_bet - self.street_bets[player])

    def max_raise_to(self, player: str) -> int:
        require(player in self.live, "Player is not in the hand.")
        return self.street_bets[player] + self.remaining[player]

    @property
    def min_raise_to(self) -> int:
        return self.current_bet + self.last_full_raise

    def effective_max_raise_to(self, player: str) -> int:
        require(player in self.live, "Player is not in the hand.")
        return _effective_max_raise_to(player, self.remaining, self.street_bets, self.live)

    def raise_reopened(self, player: str) -> bool:
        require(player in self.live, "Player is not in the hand.")
        return _raise_reopened(player, self.acted, self.street_bets,
                               self.current_bet, self.last_full_raise)


@dataclass(frozen=True)
class Pot:
    amount: int
    contributors: tuple[str, ...]  # union of contributors across merged layers
    eligible: tuple[str, ...]
    awards: tuple[tuple[str, int], ...]
    kind: str  # main, side, uncalled, final


@dataclass(frozen=True)
class Settlement:
    pots: tuple[Pot, ...]
    winnings: tuple[tuple[str, int], ...]
    refunds: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class Receipt:
    before: Game  # open hand with original actions, for undo/correction
    after: Game
    ranks: tuple[tuple[str, int], ...]
    seed: int
    settlement: Settlement


def _player(game: Game, player_id: str) -> Player:
    for p in game.players:
        if p.id == player_id:
            return p
    raise GameError(f"Unknown player: {player_id}.")


def _between_hands(game: Game) -> None:
    require(game.hand is None, "Complete or cancel the open hand first.")


def _update(game: Game, player: Player) -> Game:
    result = replace(game, players=tuple(player if p.id == player.id else p
                                         for p in game.players))
    check_balance(result)
    return result


def add_player(game: Game, player_id: str, name: str) -> Game:
    _between_hands(game)
    require(isinstance(player_id, str) and bool(player_id.strip()), "Player ID is required.")
    require(isinstance(name, str) and bool(name.strip()), "Player name is required.")
    require(all(p.id != player_id for p in game.players), "Player ID already exists.")
    result = replace(game, players=game.players + (Player(player_id, name.strip()),))
    check_balance(result)
    return result


def remove_draft_player(game: Game, player_id: str) -> Game:
    """Remove an unfunded roster entry before the session starts."""
    _between_hands(game)
    require(not is_initiated(game) and game.hands_played == 0,
            "Players can only be removed before initiating the game.")
    require(all(p.balance == p.bought_in == p.cashed_out == 0 for p in game.players),
            "Cannot remove a player from a funded session.")
    _player(game, player_id)
    result = replace(game, players=tuple(p for p in game.players if p.id != player_id))
    check_balance(result)
    return result


def rename_player(game: Game, player_id: str, name: str) -> Game:
    _between_hands(game)
    require(isinstance(name, str) and bool(name.strip()), "Player name is required.")
    return _update(game, replace(_player(game, player_id), name=name.strip()))


def reorder_players(game: Game, ids: Iterable[str]) -> Game:
    _between_hands(game)
    ids = tuple(ids)
    require(len(ids) == len(game.players) and set(ids) == {p.id for p in game.players},
            "Seating order must contain each player exactly once.")
    result = replace(game, players=tuple(_player(game, i) for i in ids))
    check_balance(result)
    return result


def set_ante(game: Game, ante: int) -> Game:
    _between_hands(game)
    amount(ante, positive=True)
    result = replace(game, ante=ante)
    check_balance(result)
    return result


def set_buy_in_unit(game: Game, chips: int) -> Game:
    """Set the session's buy-in denomination before any funding occurs."""
    _between_hands(game)
    require(not is_initiated(game) and game.hands_played == 0,
            "Minimum buy-in can only be changed before initiating the game.")
    amount(chips, positive=True)
    result = replace(game, buy_in_unit=chips)
    check_balance(result)
    return result


def set_conversion_rate(game: Game, rate: int) -> Game:
    """Set the payout denomination before the session is funded."""
    _between_hands(game)
    require(not is_initiated(game) and game.hands_played == 0,
            "Conversion rate can only be changed before initiating the game.")
    require(type(rate) is int and rate > 0,
            "Conversion rate must be a positive whole number.")
    result = replace(game, conversion_rate=rate)
    check_balance(result)
    return result


def buy_in_limit(game: Game, player_id: str) -> int | None:
    """None = unrestricted opening buy-in; 0 = no legal buy-in."""
    _between_hands(game)

    player = _player(game, player_id)
    require(player.active, "Player has left the table.")

    if player.balance != 0:
        return 0

    if not any(p.bought_in for p in game.players):
        return None

    highest = max(
        (p.balance for p in game.players if p.id != player_id and p.active),
        default=0
    )

    return highest // game.buy_in_unit * game.buy_in_unit


def buy_in(game: Game, player_id: str, chips: int) -> Game:
    limit = buy_in_limit(game, player_id)

    p = _player(game, player_id)

    require(
        p.balance == 0,
        "Buy-in is only allowed when the player has zero chips."
    )

    amount(chips, game.buy_in_unit, positive=True)

    require(
        limit is None or chips <= limit,
        f"Maximum buy-in is {limit:,} chips."
        if limit is not None else "Invalid buy-in."
    )

    return _update(
        game,
        replace(
            p,
            balance=p.balance + chips,
            bought_in=p.bought_in + chips
        )
    )


def leave_player(game: Game, player_id: str) -> Game:
    """Suspend ordinary play without removing the player's chips."""
    _between_hands(game)
    p = _player(game, player_id)
    require(p.active, "Player has already left.")
    return _update(game, replace(p, active=False,
                                 balance=p.balance + p.cashed_out, cashed_out=0))


def rejoin_player(game: Game, player_id: str) -> Game:
    _between_hands(game)
    p = _player(game, player_id)
    require(not p.active, "Player is already active.")
    # Restore chips recorded under the old cash-out-on-leave rule as well.
    return _update(game, replace(p, active=True,
                                 balance=p.balance + p.cashed_out, cashed_out=0))


def retained_stack(player: Player) -> int:
    """Full retained stack, including legacy departed-player cash-outs."""
    return player.balance if player.active else player.balance + player.cashed_out


def final_remainder(player: Player, buy_in_unit: int = BUY_IN_UNIT) -> int:
    """Every player's retained stack contributes its nonzero remainder."""
    return retained_stack(player) % buy_in_unit


def _participants(game: Game) -> dict[str, int]:
    require(game.hand is not None, "No open hand.")
    if not game.hand.final:
        return {p.id: p.balance for p in game.players if p.active and p.balance > 0}
    return {
        # Legacy receipts used only the reserved cash-out remainder as the
        # starting stack. Keep their original replay and odd-chip rules.
        p.id: p.balance if p.active or not p.cashed_out else
        final_remainder(p, game.buy_in_unit)
        for p in game.players
        if (p.active or game.hand.include_departed) and final_remainder(p, game.buy_in_unit) > 0
    }


def is_initiated(game: Game) -> bool:
    """A funded session remains initiated even if everyone later cashes out."""
    return any(p.bought_in > 0 for p in game.players)


def initiate_game(game: Game) -> Game:
    """Fund the starting roster exactly once; leave the first hand unopened."""
    _between_hands(game)
    require(not is_initiated(game) and game.hands_played == 0,
            "This game has already been initiated.")
    active = [p.id for p in game.players if p.active]
    require(len(active) >= 2, "Add at least two active players before initiating the game.")
    result = game
    for pid in active:
        result = buy_in(result, pid, game.buy_in_unit)
    check_balance(result)
    return result


def start_hand(game: Game, *, final: bool = False) -> Game:
    _between_hands(game)
    require(type(final) is bool, "Final flag must be boolean.")
    result = replace(game, hand=Hand(final=final, include_departed=final))
    require(len(_participants(result)) >= 2, "At least two eligible players are required.")
    check_balance(result)
    return result


def cancel_hand(game: Game) -> Game:
    require(game.hand is not None, "No open hand.")
    result = replace(game, hand=None)
    check_balance(result)
    return result


def _street_closed(remaining: Mapping[str, int], street: Mapping[str, int],
                   folded: set[str] | frozenset[str]) -> bool:
    live = set(remaining) - folded
    if len(live) <= 1:
        return True
    target = max(street.values(), default=0)
    return all(remaining[p] == 0 or street[p] == target for p in live)


def _effective_max_raise_to(player, remaining, street, live):
    """House rule: never raise beyond the highest reachable opposing street bet."""
    opponent_max = max((street[q] + remaining[q] for q in live
                        if q != player and remaining[q] > 0), default=0)
    return min(street[player] + remaining[player], opponent_max)


def _raise_reopened(player, acted, street, target, last_full_raise):
    # A short all-in does not reopen a prior action until the cumulative
    # increase faced by that player reaches the last full raise increment.
    return player not in acted or target - street[player] >= last_full_raise


def hand_view(game: Game) -> HandView:
    """Replay actions from settled balances; ante is separate from street bets."""
    require(game.hand is not None, "No open hand.")
    stacks = _participants(game)
    require(len(stacks) >= 2, "At least two eligible players are required.")
    amount(game.ante, positive=True)
    contributions = {p: s % game.buy_in_unit if game.hand.final else min(s, game.ante)
                     for p, s in stacks.items()}
    remaining = {p: s - contributions[p] for p, s in stacks.items()}
    street = dict.fromkeys(stacks, 0)
    folded: set[str] = set()
    street_no = 0
    last_full_raise = game.ante
    acted: set[str] = set()
    require(not game.hand.final or not game.hand.actions, "Final round has no betting actions.")
    for a in game.hand.actions:
        live = set(stacks) - folded
        require(len(live) > 1, "Only one player remains; settle the hand.")
        if a.kind == 'next_street':
            require(a.player is None and a.value is None, "Next street takes no arguments.")
            require(_street_closed(remaining, street, folded), "Outstanding calls must be resolved.")
            street_no += 1
            require(street_no <= 3, "No betting street after the river.")
            street = dict.fromkeys(stacks, 0)
            last_full_raise = game.ante
            acted.clear()
            continue
        p = a.player
        require(p in live, "Player is not in the hand or has folded.")
        require(remaining[p] > 0, "Player is already all-in.")
        require(a.kind == 'raise_to' or a.value is None, "Unexpected action amount.")
        target = max(street.values(), default=0)
        due = target - street[p]
        if a.kind == 'fold':
            folded.add(p)
            continue
        if a.kind == 'check':
            require(due == 0, "Cannot check while facing a bet.")
            chips = 0
        elif a.kind == 'call':
            chips = min(due, remaining[p])
        elif a.kind == 'raise_to':
            amount(a.value, positive=True)
            maximum = street[p] + remaining[p]
            require(a.value <= maximum, f"Maximum raise-to amount is {maximum:,}.")
            require(a.value > target, "Raise-to amount must exceed the current bet.")
            chips = a.value - street[p]
        elif a.kind == 'all_in':
            chips = remaining[p]
        else:
            raise GameError(f"Unknown action: {a.kind}.")

        new_bet = street[p] + chips
        if new_bet > target:
            maximum = _effective_max_raise_to(p, remaining, street, live)
            require(maximum > target, "No opponent can respond to a raise; use Call.")
            require(_raise_reopened(p, acted, street, target, last_full_raise),
                    "A short all-in has not reopened betting for this player; use Call or Fold.")
            require(new_bet <= maximum, f"Maximum raise-to amount is {maximum:,}.")
            increment = new_bet - target
            # A true all-in or the house-rule effective maximum may be short.
            # A short raise never reduces the next full raise increment.
            require(increment >= last_full_raise or new_bet == maximum,
                    f"Minimum raise-to amount is {target + last_full_raise:,}.")
            if increment >= last_full_raise:
                last_full_raise = increment

        remaining[p] -= chips
        street[p] = new_bet
        contributions[p] += chips
        acted.add(p)
    return HandView(remaining, contributions, street, frozenset(folded), street_no,
                    last_full_raise, frozenset(acted))


def replace_actions(game: Game, actions: Iterable[Action]) -> Game:
    require(game.hand is not None, "No open hand.")
    require(not game.hand.final, "Final round has no betting actions.")
    actions = tuple(actions)
    require(all(isinstance(a, Action) for a in actions), "Invalid action object.")
    result = replace(game, hand=replace(game.hand, actions=actions))
    check_balance(result)  # replays and validates entire sequence atomically
    return result


def act(game: Game, action: Action) -> Game:
    require(game.hand is not None, "No open hand.")
    return replace_actions(game, game.hand.actions + (action,))


def edit_action(game: Game, index: int, action: Action | None) -> Game:
    """Replace one action, or delete it with None. Invalid replay is rejected."""
    require(game.hand is not None, "No open hand.")
    actions = list(game.hand.actions)
    require(type(index) is int and 0 <= index < len(actions), "Invalid action index.")
    if action is None:
        del actions[index]
    else:
        actions[index] = action
    return replace_actions(game, actions)


def check_balance(game: Game) -> None:
    """Raise GameError rather than relying on assert (which Python can disable)."""
    amount(game.ante, positive=True)
    amount(game.buy_in_unit, positive=True)
    require(type(game.conversion_rate) is int and game.conversion_rate > 0,
            "Conversion rate must be a positive whole number.")
    require(type(game.hands_played) is int and game.hands_played >= 0, "Invalid hand count.")
    require(len({p.id for p in game.players}) == len(game.players), "Duplicate player IDs.")
    for p in game.players:
        amount(p.balance)
        amount(p.bought_in, game.buy_in_unit)
        amount(p.cashed_out)
        require(p.active or not (p.balance and p.cashed_out),
                "Departed player has mixed legacy and retained balances.")
    view = hand_view(game) if game.hand is not None else None
    effective = {p.id: p.balance for p in game.players}
    reserved = 0
    if view:
        effective.update(view.remaining)
        starting = _participants(game)
        for pid, bet in view.contributions.items():
            amount(bet)
            amount(view.remaining[pid])
            require(view.remaining[pid] + bet == starting[pid], "Player balance mismatch.")
            player = _player(game, pid)
            if not player.active:
                require(game.hand.final and game.hand.include_departed,
                        "Invalid departed participant.")
                if player.cashed_out:
                    # Compatibility with old final-hand receipts only.
                    require(view.remaining[pid] == 0, "Invalid legacy reserve.")
                    reserved += bet
    total = sum(effective.values()) + (view.pot if view else 0)
    expected = sum(p.bought_in - p.cashed_out for p in game.players) + reserved
    require(total == expected, f"Chip conservation failed: {total:,} != {expected:,}.")


def _winners(eligible: tuple[str, ...], ranks: Mapping[str, int]) -> tuple[str, ...]:
    require(bool(eligible), "Pot has no eligible winner; correct the betting actions.")
    if len(eligible) == 1:
        return eligible
    ranked = [p for p in eligible if p in ranks]
    if not ranked:
        raise MissingWinnerRank(eligible)
    best = min(ranks[p] for p in ranked)
    return tuple(p for p in ranked if ranks[p] == best)


def _split(chips: int, winners: tuple[str, ...], stacks: Mapping[str, int],
           rng: Random) -> tuple[tuple[str, int], ...]:
    units, extra = divmod(chips // CHIP, len(winners))
    # Smaller STARTING stacks receive odd chips first; shuffle only decides ties.
    priority = sorted(winners)
    if extra:
        rng.shuffle(priority)
        priority.sort(key=lambda p: stacks[p])
    bonus = set(priority[:extra])
    return tuple((p, (units + (p in bonus)) * CHIP) for p in sorted(winners))


def allocate_pots(contributions: Mapping[str, int], folded: Iterable[str],
                  ranks: Mapping[str, int], starting_stacks: Mapping[str, int],
                  *, seed: int, final: bool = False,
                  buy_in_unit: int = BUY_IN_UNIT) -> Settlement:
    """Pure side-pot allocator. Missing ranks mean below any entered rank.

    For each contested pot with multiple eligible players at least one rank must
    be entered. A one-contributor layer is refunded, not counted as winnings.
    """
    require(type(seed) is int, "An integer settlement seed is required.")
    require(type(final) is bool, "Final flag must be boolean.")
    ids = set(contributions)
    folded = set(folded)
    require(ids == set(starting_stacks), "Contribution and starting-stack players must match.")
    require(folded <= ids, "Unknown folded player.")
    for p in ids:
        amount(starting_stacks[p])
        amount(contributions[p])
        require(contributions[p] <= starting_stacks[p], "Contribution exceeds starting balance.")
    require(bool(ids - folded), "At least one player must remain.")
    validate_winner_ranks(ranks, ids - folded)
    rng = Random(seed)
    winnings = dict.fromkeys(sorted(ids), 0)
    refunds = dict.fromkeys(sorted(ids), 0)
    pots: list[Pot] = []
    if final:
        amount(buy_in_unit, positive=True)
        require(not folded, "No folds in the final round.")
        require(len(ids) >= 2 and all(contributions[p] == starting_stacks[p] % buy_in_unit
                                     and contributions[p] > 0 for p in ids),
                "Final participants must contribute their nonzero remainders.")
        eligible = tuple(sorted(ids))
        chips = sum(contributions.values())
        awards = _split(chips, _winners(eligible, ranks), starting_stacks, rng)
        pots.append(Pot(chips, eligible, eligible, awards, 'final'))
        for p, won in awards:
            winnings[p] += won
    else:
        # First create contribution layers. Merge adjacent contested layers
        # with identical eligibility before splitting: a folded player's
        # contribution must not create a separate odd-chip rounding event.
        layers: list[tuple[int, tuple[str, ...], tuple[str, ...], bool]] = []
        previous = 0
        for level in sorted({v for v in contributions.values() if v > 0}):
            contributors = tuple(sorted(p for p in ids if contributions[p] >= level))
            chips = (level - previous) * len(contributors)
            previous = level
            eligible = tuple(p for p in contributors if p not in folded)
            uncalled = len(contributors) == 1
            if layers and not uncalled and not layers[-1][3] and layers[-1][2] == eligible:
                old_chips, old_contributors, _, _ = layers[-1]
                layers[-1] = (old_chips + chips, old_contributors, eligible, False)
            else:
                layers.append((chips, contributors, eligible, uncalled))
        for chips, contributors, eligible, uncalled in layers:
            if uncalled:
                p = contributors[0]
                refunds[p] += chips
                pots.append(Pot(chips, contributors, (), ((p, chips),), 'uncalled'))
                continue
            awards = _split(chips, _winners(eligible, ranks), starting_stacks, rng)
            pots.append(Pot(chips, contributors, eligible, awards, 'main' if not pots else 'side'))
            for p, won in awards:
                winnings[p] += won
    require(sum(winnings.values()) + sum(refunds.values()) == sum(contributions.values()),
            "Pot allocation does not conserve chips.")
    return Settlement(tuple(pots), tuple(winnings.items()), tuple(refunds.items()))


def settle_hand(game: Game, ranks: Mapping[str, int], *, seed: int) -> tuple[Game, Receipt]:
    require(game.hand is not None, "No open hand.")
    check_balance(game)
    view = hand_view(game)
    require(game.hand.final or _street_closed(view.remaining, view.street_bets, view.folded),
            "Outstanding calls must be resolved before settling.")
    result = allocate_pots(view.contributions, view.folded, ranks, _participants(game),
                           seed=seed, final=game.hand.final, buy_in_unit=game.buy_in_unit)
    won, refunded = dict(result.winnings), dict(result.refunds)
    players = []
    for p in game.players:
        if p.id not in view.remaining:
            players.append(p)
            continue
        payout = won[p.id] + refunded[p.id]
        if not p.active and p.cashed_out:
            # Preserve the accounting of legacy final-hand receipts.
            players.append(replace(p, cashed_out=p.cashed_out - view.contributions[p.id] + payout))
        else:
            players.append(replace(p, balance=view.remaining[p.id] + payout))
    after = replace(game, players=tuple(players), hand=None, hands_played=game.hands_played+1)
    check_balance(after)
    return after, Receipt(game, after, tuple(sorted(ranks.items())), seed, result)


def undo_hand(game: Game, receipt: Receipt) -> Game:
    """Reopen the last completed hand. Refuse if later state changes exist."""
    require(game == receipt.after, "Cannot undo: game has changed since this settlement.")
    check_balance(receipt.before)
    return receipt.before


def standings(game: Game) -> tuple[dict, ...]:
    """Current available chips and net result; pot commitments are not losses yet."""
    view = hand_view(game) if game.hand is not None else None
    return tuple({'id': p.id, 'name': p.name, 'active': p.active,
                  'balance': retained_stack(p) - (view.contributions.get(p.id, 0) if view else 0),
                  'committed': view.contributions.get(p.id, 0) if view else 0,
                  'bought_in': p.bought_in, 'cashed_out': p.cashed_out, 'net': p.net}
                 for p in game.players)


def settlement_payments(game: Game) -> dict[str, tuple[tuple[str, int], ...]]:
    """Suggest transfers from net losers to net winners; never mutate balances.

    Process largest original debts first. For each debt, choose the creditor
    with the largest remaining claim, then repeat until the debt is covered.
    This minimizes the number of recipients for that debtor given the claims
    still available, with priority going to the largest losers. It does not
    promise a globally minimum number of transfers. Ties use seating order.
    """
    _between_hands(game)
    check_balance(game)
    require(sum(p.net for p in game.players) == 0, "Net results do not balance.")
    seat = {p.id: i for i, p in enumerate(game.players)}
    creditors = {p.id: p.net for p in game.players if p.net > 0}
    debtors = sorted((p for p in game.players if p.net < 0),
                     key=lambda p: (p.net, seat[p.id]))
    payments = {p.id: () for p in game.players}
    for debtor in debtors:
        remaining = -debtor.net
        transfers = []
        while remaining:
            require(bool(creditors), "Unmatched settlement debt.")
            recipient = min(creditors, key=lambda pid: (-creditors[pid], seat[pid]))
            chips = min(remaining, creditors[recipient])
            transfers.append((recipient, chips))
            remaining -= chips
            creditors[recipient] -= chips
            if creditors[recipient] == 0:
                del creditors[recipient]
        payments[debtor.id] = tuple(transfers)
    require(not creditors, "Unmatched settlement credit.")
    return payments


def converted_settlement(game: Game, payments=None):
    """Convert suggested transfers to hundredths of a settlement unit.

    Round each transfer half up. Derive net amounts from those same rounded
    transfers so the displayed amounts owed and received always reconcile.
    """
    rate = game.conversion_rate
    require(type(rate) is int and rate > 0,
            "Conversion rate must be a positive whole number.")
    if payments is None:
        payments = settlement_payments(game)
    net = dict.fromkeys((p.id for p in game.players), 0)
    converted = {}
    for payer, transfers in payments.items():
        entries = []
        for recipient, chips in transfers:
            cents = (200 * chips + rate) // (2 * rate)
            if cents:
                entries.append((recipient, cents))
                net[payer] -= cents
                net[recipient] += cents
        converted[payer] = tuple(entries)
    return net, converted


def format_settlement_amount(cents: int, *, signed: bool = False) -> str:
    """Format integer hundredths without floating-point arithmetic."""
    whole, fraction = divmod(abs(cents), 100)
    prefix = '-' if cents < 0 else '+' if signed and cents > 0 else ''
    return f'{prefix}{whole:,}' + (f'.{fraction:02d}' if fraction else '')
