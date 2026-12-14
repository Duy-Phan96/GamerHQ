"""Offline coverage for the cache-only catalog presentation."""
from types import SimpleNamespace

import config
from services.game_catalog_service import member_counts, sections


def game(game_id, name, role_id=None):
    return {"id": game_id, "name": name, "role_id": role_id}


def test_every_title_has_one_valid_alphabetic_bucket():
    games = [
        game(1, "alpha"), game(2, "Zelda"),
        game(3, "ǰourney"), game(4, "ßeta"), game(5, "ﬀ game"),
        game(6, "Élan"), game(7, "7 Days"), game(8, "日本"),
        game(9, "🎮 Game"), game(10, ""),
    ]
    grouped = sections(games, {})
    assert set(grouped) == {"🔥 Popular", "A", "Z", "#"}
    assert grouped["A"] == [games[0]]
    assert grouped["Z"] == [games[1]]
    assert {g["id"] for g in grouped["#"]} == set(range(3, 11))
    all_ids = [g["id"] for key, rows in grouped.items()
               if key != "🔥 Popular" for g in rows]
    assert sorted(all_ids) == list(range(1, 11))


def test_popular_order_limit_and_full_alphabetic_list(monkeypatch):
    monkeypatch.setattr(config, "POPULAR_GAMES_COUNT", 2)
    games = [game(4, "Beta"), game(3, "alpha"), game(2, "Alpha"),
             game(1, "ǰourney")]
    grouped = sections(games, {1: 9, 2: 3, 3: 3, 4: 0})
    assert [g["id"] for g in grouped["🔥 Popular"]] == [1, 2]
    assert [g["id"] for g in grouped["A"]] == [2, 3]
    assert grouped["#"] == [games[-1]]
    assert grouped["B"] == [games[0]]
    assert sections([], {}) == {}


def test_cached_member_counts_do_not_double_count_roles():
    games = [game(1, "Alpha", 11), game(2, "Beta", 22),
             game(3, "Other"), game(4, "Alias", 11)]
    def member(*role_ids):
        return SimpleNamespace(roles=[SimpleNamespace(id=r) for r in role_ids])

    guild = SimpleNamespace(members=[member(11, 11, 99), member(11, 22)])
    assert member_counts(guild, games) == {1: 2, 2: 1, 3: 0, 4: 2}
