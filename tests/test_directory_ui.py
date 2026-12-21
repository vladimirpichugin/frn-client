"""Exercise the catalog with synthetic results and no network traffic."""

from unittest.mock import Mock

import pytest

from frnclient.directory import Directory
from frnclient.settings import favorite_key
from frnclient.style import configure

RU = dict(host="radio.ru", port=10024, net="Москва", country="RU", count=3)
DE = dict(host="radio.de", port=10024, net="Berlin", country="DE", count=12)
FR = dict(host="radio.fr", port=10024, net="Paris", country="FR", count=6)
OTHER = dict(host="other.de", port=10024, net="Hamburg", country="DE", count=1)
ABSENT = dict(host="::1", port=10024, net="Echo")


@pytest.fixture
def dialog(root, monkeypatch):
    configure(root)
    root.attributes("-alpha", 0)
    root.deiconify()
    monkeypatch.setattr(Directory, "deiconify", lambda self: self.attributes("-alpha", 0))
    favorites = [ABSENT, dict(host="RADIO.DE", port=10024, net="berlin")]

    def toggle(row):
        for item in favorites:
            if favorite_key(item) == favorite_key(row):
                favorites.remove(item)
                break
        else:
            favorites.append({k: row[k] for k in ("host", "port", "net")})
        return favorites

    panel = Directory(
        root,
        1,
        Mock(),
        favorites=favorites,
        toggle_favorite=toggle,
        reload_directory=Mock(),
        measure=Mock(),
        cancel_measure=Mock(),
        auto_ping=False,
        save_auto_ping=Mock(),
    )
    try:
        yield panel
    finally:
        if panel.winfo_exists():
            panel.destroy()


def test_cached_ping_groups_and_refresh_preserve_selection_and_collapsed_country(dialog):
    rows = [
        dict(FR, latency_ms=35),
        dict(DE, latency_ms=20),
        dict(OTHER, latency_ms=10),
        dict(RU, latency_ms=100),
    ]
    dialog.populate(rows)
    tree = dialog.tree
    assert tree.get_children() == ("Россия", "Германия", "Франция")
    first, second = tree.get_children("Германия")
    assert tree.item(first, "text") == "Hamburg"
    assert tree.set(first, "ping") == "10 мс"
    assert tree.set(second, "star") == "★"
    tree.item("Россия", open=False)
    tree.selection_set(second)
    dialog.reload_button.invoke()
    dialog.reload_directory.assert_called_once_with()
    dialog.populate(list(reversed(rows)))
    assert tree.selection() == (second,)
    assert not tree.item("Россия", "open")
    dialog.measure.assert_not_called()
    dialog.select()
    dialog.choose.assert_called_once_with(rows[1])


def test_auto_ping_is_opt_in_and_respects_search_and_refresh(dialog):
    dialog.search.set("Москва")
    dialog.populate([RU, DE])
    dialog.measure.assert_not_called()
    dialog.save_auto_ping.side_effect = OSError("Нет места")
    dialog.auto_button.invoke()
    assert not dialog.auto_ping.get() and "Нет места" in dialog.info.cget("text")
    dialog.measure.assert_not_called()
    dialog.save_auto_ping.side_effect = None
    dialog.auto_button.invoke()
    dialog.save_auto_ping.assert_called_with(True)
    dialog.measure.assert_called_once_with([RU])
    dialog.latency({})
    dialog.reload_button.invoke()
    dialog.populate([RU, DE])
    assert dialog.measure.call_count == 2
    dialog.auto_button.invoke()
    dialog.save_auto_ping.assert_called_with(False)
    dialog.cancel_measure.assert_called_once_with()
    dialog.populate([RU, DE])
    assert dialog.measure.call_count == 2


def test_measurement_updates_shared_hosts_then_resorts_without_retargeting_selection(dialog):
    echo = dict(DE, net="Echo", count=0)
    dialog.populate([DE, echo, OTHER, FR, RU])
    tree = dialog.tree
    dialog.search.set("ГЕРМАН")
    before = tree.get_children("Германия")
    selected = before[0]
    tree.selection_set(selected)
    dialog.measure_button.invoke()
    dialog.measure.assert_called_once_with([DE, echo, OTHER])
    dialog.latency({("radio.de", 10024): 25.3})
    assert tree.get_children("Германия") == before
    assert sum(tree.set(row, "ping") == "25 мс" for row in before) == 2
    dialog.latency({("other.de", 10024): 8.0})
    dialog.latency({})
    assert tree.item(tree.get_children("Германия")[0], "text") == "Hamburg"
    assert tree.selection() == (selected,)
    dialog.search.set("")
    dialog.measure_button.invoke()
    dialog.latency({("radio.ru", 10024): None})
    assert tree.set(tree.get_children("Россия")[0], "ping") == "Нет ответа"
    dialog.measure_button.invoke()
    dialog.cancel_measure.assert_called_once_with()
    dialog.measure_button.invoke()
    dialog.destroy()
    assert dialog.cancel_measure.call_count == 2


def test_favorites_include_unlisted_networks_but_only_measure_listed_ones(dialog):
    dialog.populate([RU, DE])
    dialog.favorites_only.set(True)
    tree = dialog.tree
    assert tree.get_children() == ("Германия", "Нет в каталоге")
    dialog.measure_button.invoke()
    dialog.measure.assert_called_once_with([DE])
    dialog.latency({})
    dialog.search.set("[::1]:10024")
    assert dialog.measure_button.instate(["disabled"])
    (row,) = tree.get_children("Нет в каталоге")
    tree.selection_set(row)
    dialog.select()
    dialog.choose.assert_called_once_with(ABSENT)


def test_star_click_and_space_toggle_without_choosing_network(dialog):
    dialog.populate([RU, DE])
    dialog.wm_deiconify()
    dialog.update()
    tree = dialog.tree
    (row,) = tree.get_children("Россия")
    x, y, w, h = tree.bbox(row, "star")
    tree.event_generate("<Button-1>", x=x + w // 2, y=y + h // 2)
    dialog.update()
    assert tree.set(row, "star") == "★"
    tree.focus_force()
    dialog.update()
    tree.event_generate("<space>")
    dialog.update()
    assert tree.set(row, "star") == "☆"
    assert tree.selection() == (row,)
    dialog.choose.assert_not_called()


def test_minimum_window_keeps_stars_visible_and_unlisted_favorites_editable(dialog):
    dialog.error("Каталог FRN. Нет соединения")
    dialog.favorites_only.set(True)
    dialog.geometry("%dx%d" % dialog.minsize())
    dialog.wm_deiconify()
    dialog.update()
    tree = dialog.tree
    assert dialog.measure_button.instate(["disabled"])
    assert tree.xview() == (0.0, 1.0)
    assert dialog.entry.winfo_width() > 60
    assert dialog.reload_button.winfo_width() >= dialog.reload_button.winfo_reqwidth()
    first, second = tree.get_children("Нет в каталоге")
    for iid in (first, second):
        tree.selection_set(iid)
        dialog.update()
        dialog.favorite_button.invoke()
    assert not tree.get_children()
    assert "В избранном пока нет сетей" in dialog.empty.cget("text")
    dialog.choose.assert_not_called()


def test_refresh_does_not_scroll_back_to_an_offscreen_selection(dialog):
    dialog.populate([dict(RU, net=f"Сеть {n:03}") for n in range(80)])
    dialog.wm_deiconify()
    dialog.update()
    tree = dialog.tree
    first = tree.get_children("Россия")[0]
    tree.selection_set(first)
    tree.yview_moveto(0.7)
    dialog.update()
    assert not tree.bbox(first)
    position = tree.yview()
    dialog.measure_button.invoke()
    dialog.latency({("radio.ru", 10024): 25.3})
    dialog.latency({})
    dialog.update()
    assert tree.selection() == (first,)
    assert tree.yview() == position


def test_failed_favorite_save_and_failed_reload_keep_existing_rows(dialog):
    dialog.populate([DE, FR])
    tree = dialog.tree
    (row,) = tree.get_children("Германия")
    tree.selection_set(row)
    dialog.toggle_favorite = Mock(side_effect=OSError("Нет места"))
    dialog._toggle()
    assert tree.set(row, "star") == "★"
    assert "Нет места" in dialog.info.cget("text")
    dialog.reload_button.invoke()
    dialog.error("Сервер недоступен")
    assert "Сервер недоступен" in dialog.info.cget("text")
    assert dialog.reload_button.instate(["!disabled"])
    assert tree.selection() == (row,)
    dialog.reload_button.invoke()
    dialog.populate([])
    assert "Каталог пуст" in dialog.empty.cget("text")
    assert dialog.select_button.instate(["disabled"])
    assert dialog.measure_button.instate(["disabled"])
    dialog.search.set("12345")
    assert "Ничего не найдено" in dialog.empty.cget("text")
