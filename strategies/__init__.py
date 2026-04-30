"""戦略モジュール初期化。

@register デコレータを各戦略ファイルが使用するため、
main.py 起動時に全戦略モジュールを import してレジストリに登録する。
"""


def load_all() -> None:
    """全戦略モジュールを遅延importして @register を実行。

    main.py の起動時に1度だけ呼ぶ。
    """
    from strategies import new_high  # noqa: F401
    # from strategies import new_low  # Phase 7
    from strategies import us_new_high  # noqa: F401
