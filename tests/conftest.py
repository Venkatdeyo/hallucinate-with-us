import pytest

from seed import generate


@pytest.fixture(scope="session", autouse=True)
def data(tmp_path_factory):
    import os
    os.environ["UTILICO_DATA_DIR"] = str(tmp_path_factory.mktemp("data"))
    generate.build()
