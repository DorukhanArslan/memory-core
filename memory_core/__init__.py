"""Keep the original import paths usable with a single SDK instance."""

from importlib import import_module
from importlib.machinery import ModuleSpec
from importlib.util import find_spec
import sys

import memory_remains as _sdk


def _canonical(name):
    return _sdk.__name__ + name[len(__name__):]


class _LegacyImports:
    """Resolve only old submodule names, including those first used after startup."""

    def find_spec(self, fullname, path, target=None):
        if not fullname.startswith(__name__ + "."):
            return None
        spec = find_spec(_canonical(fullname))
        if spec is None:
            return None
        return ModuleSpec(fullname, self, origin=spec.origin,
                          is_package=spec.submodule_search_locations is not None)

    def create_module(self, spec):
        # Let Python initialize a temporary module so the real one keeps its spec.
        return None

    def exec_module(self, module):
        sys.modules[module.__name__] = import_module(_canonical(module.__name__))

    def get_code(self, fullname):
        # Support saved repair commands that use python -m with the old name.
        name = _canonical(fullname)
        return find_spec(name).loader.get_code(name)


sys.meta_path.insert(0, _LegacyImports())
sys.modules[__name__] = _sdk
