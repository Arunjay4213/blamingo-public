from pkg import a, b


def test_the_submodule_used_after_one_that_imports_it():
    assert a.doubled() == 2
    assert b.value() == 1


def test_the_submodule_used_first():
    assert b.value() == 1
