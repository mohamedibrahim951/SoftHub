from package_managers.apt import Apt
from package_managers.dnf import Dnf
from package_managers.pacman import Pacman

_MANAGERS = {"apt": Apt, "dnf": Dnf, "pacman": Pacman}


def get_manager(name):
    factory = _MANAGERS.get(name)
    return factory() if factory else None
