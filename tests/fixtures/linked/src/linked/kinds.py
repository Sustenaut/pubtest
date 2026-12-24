"""The kinds of goods: a class, and a function defined only when an import fails."""

try:
    import a_package_nobody_has
except ImportError:
    a_package_nobody_has = None

    def fallback():
        return "tools"


class Kinds:
    def named(self):
        return fallback()
