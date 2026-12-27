from factory.sizes import find_large_parts


def test_only_large_files_and_classes_are_named(tmp_path):
    small = tmp_path / "small.py"
    small.write_text("class Small:\n    pass\n")
    large = tmp_path / "large.py"
    large.write_text("class Large:\n" + "    x = 1\n" * 400)

    assert find_large_parts(small) == []
    assert find_large_parts(large) == [
        f"{large} has 401 lines",
        f"{large}: class Large has 401 lines",
    ]
