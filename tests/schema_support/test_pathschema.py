import logging
import pytest

import os.path

from pathlib import Path
from unittest.mock import patch

from siliconcompiler import Project, Design
from siliconcompiler.schema import BaseSchema
from siliconcompiler.schema import EditableSchema, Parameter
from siliconcompiler.schema.parametervalue import PathNodeValue
from siliconcompiler.schema_support.pathschema import PathSchemaBase, PathSchema, \
    PathSchemaSimpleBase
from siliconcompiler.package import FileResolver


def test_init():
    schema = PathSchema()
    assert schema.getkeys() == ("dataroot",)


def test_get_registered_sources():
    schema = PathSchema()
    assert schema.getkeys("dataroot") == tuple([])


def test_set_dataroot():
    schema = PathSchema()
    schema.set_dataroot("testsource", "file://.")
    assert schema.get("dataroot", "testsource", "path") == "file://."
    assert schema.get("dataroot", "testsource", "tag") is None


def test_set_dataroot_path_only():
    schema = PathSchema()
    schema.set_dataroot(path="file://.")
    assert schema.get("dataroot", "root", "path") == "file://."
    assert schema.get("dataroot", "root", "tag") is None


def test_set_dataroot_require_path():
    schema = PathSchema()
    with pytest.raises(ValueError, match=r"^path must be specified$"):
        schema.set_dataroot()


def test_set_dataroot_not_overwrite():
    schema = PathSchema()
    schema.set_dataroot("testsource", "file://.")
    with pytest.raises(ValueError, match=r"^testsource has already been defined$"):
        schema.set_dataroot("testsource", "file://test")
    assert schema.get("dataroot", "testsource", "path") == "file://."
    assert schema.get("dataroot", "testsource", "tag") is None


def test_set_dataroot_not_overwrite_same():
    schema = PathSchema()
    schema.set_dataroot("testsource", "file://.")
    with pytest.raises(ValueError, match=r"^testsource has already been defined$"):
        schema.set_dataroot("testsource", "file://.", tag="v0.1")
    assert schema.get("dataroot", "testsource", "path") == "file://."
    assert schema.get("dataroot", "testsource", "tag") is None


def test_set_dataroot_not_overwrite_same_tag():
    schema = PathSchema()
    schema.set_dataroot("testsource", "file://.")
    schema.set_dataroot("testsource", "file://.")
    assert schema.get("dataroot", "testsource", "path") == "file://."
    assert schema.get("dataroot", "testsource", "tag") is None


def test_set_dataroot_overwrite():
    schema = PathSchema()
    schema.set_dataroot("testsource", "file://.")
    schema.set_dataroot("testsource", "file://test", clobber=True)
    assert schema.get("dataroot", "testsource", "path") == "file://test"
    assert schema.get("dataroot", "testsource", "tag") is None


def test_set_dataroot_with_ref():
    schema = PathSchema()
    schema.set_dataroot("testsource", "file://.", "ref")
    assert schema.get("dataroot", "testsource", "path") == "file://."
    assert schema.get("dataroot", "testsource", "tag") == "ref"


def test_set_dataroot_with_file():
    schema = PathSchema()
    with open("test.txt", "w") as f:
        f.write("test")

    schema.set_dataroot("testsource", "test.txt")
    assert schema.get("dataroot", "testsource", "path") == os.path.abspath(".")
    assert schema.get("dataroot", "testsource", "tag") is None


def test_find_files():
    class Test(PathSchema):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("file", Parameter("file"))

    test = Test()
    test.set_dataroot("testsource", "file://.")
    param = test.set("file", "test.txt")
    param.set("testsource", field="dataroot")

    with open("test.txt", "w") as f:
        f.write("test")

    assert test.find_files("file") == os.path.abspath("test.txt")


def test_find_files_no_source():
    class Test(PathSchema):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("file", Parameter("file"))

    test = Test()
    param = test.set("file", "test.txt")
    param.set("testsource", field="dataroot")

    with pytest.raises(ValueError,
                       match=r"^Resolver for testsource not provided: \[file\]$"):
        test.find_files("file")


def test_find_files_dir():
    class Test(PathSchema):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("dir", Parameter("dir"))

    test = Test()
    test.set_dataroot("testsource", "file://.")
    param = test.set("dir", "test")
    param.set("testsource", field="dataroot")

    os.makedirs("test", exist_ok=True)

    assert test.find_files("dir") == os.path.abspath("test")


def test_find_files_no_sources():
    class Test(PathSchema):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("dir", Parameter("dir"))

    test = Test()
    assert test.set("dir", "test")

    os.makedirs("test", exist_ok=True)

    assert test.find_files("dir") == os.path.abspath("test")


def test_find_files_cwd(monkeypatch):
    class Test(PathSchemaBase):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("dir", Parameter("dir"))

    test = Project(Design("testdesign"))
    EditableSchema(test).insert("test", Test())
    monkeypatch.setattr(test, "_Project__cwd", "cwd")

    assert test.set("test", "dir", "test")

    os.makedirs("cwd/test", exist_ok=True)

    assert test.find_files("test", "dir") == os.path.abspath("cwd/test")


def test_find_files_collectiondir():
    class Test(Project):
        def __init__(self):
            super().__init__(Design("testdesign"))

            t = PathSchemaBase()
            schema = EditableSchema(t)
            schema.insert("dir", Parameter("dir"))

            schema = EditableSchema(self)
            schema.insert("test", t)

    test = Test()
    assert test.set("test", "dir", "test")

    collected_path = PathNodeValue.generate_hashed_collection_path("test", None)
    os.makedirs(os.path.join("collect", collected_path), exist_ok=True)

    with patch("siliconcompiler.schema_support.pathschema.collectiondir") as collect:
        collect.return_value = os.path.abspath("collect")
        assert test.find_files("test", "dir") == \
            os.path.abspath(os.path.join("collect", collected_path))
        collect.assert_called_once()


def test_find_files_keypath():
    class Test(PathSchema):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("file", Parameter("file"))
            schema.insert("ref", Parameter("dir"))

    class Root(BaseSchema):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("ref", Parameter("dir"))
            schema.insert("test", Test())

        def find_files(self, *keypath, missing_ok=False, step=None, index=None):
            return super()._find_files(*keypath, missing_ok=missing_ok, step=step, index=index)

    root = Root()
    test = root.get("test", field="schema")
    test.set_dataroot("keyref", "key://ref")
    assert root.set("ref", "test")
    os.makedirs("test", exist_ok=True)
    param = test.set("file", "test.txt")
    param.set("keyref", field="dataroot")

    with open("test/test.txt", "w") as f:
        f.write("test")

    assert test._find_files("file") == os.path.abspath("test/test.txt")


def test_get_dataroot():
    schema = PathSchema()
    schema.set_dataroot("testsource", "file://.")
    assert schema.get_dataroot("testsource") == os.path.abspath(".")


def test_get_dataroot_not_found():
    schema = PathSchema()
    with pytest.raises(ValueError, match=r"^testsource is not a recognized source$"):
        schema.get_dataroot("testsource")


@pytest.mark.parametrize("name,expect", [
    ("base", "missing"),
    ("sub", os.path.join("missing", "lib")),
])
def test_get_dataroot_missing_ok(name, expect):
    """missing_ok returns where a missing dataroot would be, also through a
    dataroot://, without caching it. The error names the dataroot that is missing."""
    schema = PathSchema()
    schema.set_dataroot("base", "file://missing")
    schema.set_dataroot("sub", "dataroot://base/lib")

    assert schema.get_dataroot(name, missing_ok=True) == os.path.abspath(expect)
    with pytest.raises(FileNotFoundError, match=r"^Unable to locate 'base' at "):
        schema.get_dataroot(name)


@pytest.mark.parametrize("path", ["$SC_TEST_UNSET/pdk", "/opt/${SC_TEST_UNSET}/pdk"])
@pytest.mark.parametrize("name", ["base", "sub"])
def test_get_dataroot_missing_ok_unset_env(monkeypatch, path, name):
    """missing_ok still raises for a dataroot whose environment variable is not set."""
    monkeypatch.delenv("SC_TEST_UNSET", raising=False)
    schema = PathSchema()
    schema.set_dataroot("base", path)
    schema.set_dataroot("sub", "dataroot://base/lib")

    with pytest.raises(ValueError, match=r"^Unable to resolve 'base', environment "
                                         r"variable not set: SC_TEST_UNSET$"):
        schema.get_dataroot(name, missing_ok=True)


def test_get_dataroot_keypath():
    class Test(PathSchema):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("file", Parameter("file"))
            schema.insert("ref", Parameter("dir"))

    class Root(BaseSchema):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("ref", Parameter("dir"))
            schema.insert("test", Test())

        def find_files(self, *keypath, missing_ok=False, step=None, index=None):
            return super()._find_files(*keypath, missing_ok=missing_ok, step=step, index=index)

    root = Root()
    test = root.get("test", field="schema")
    test.set_dataroot("keyref", "key://ref")
    assert root.set("ref", "test")
    os.makedirs("test", exist_ok=True)

    assert test.get_dataroot("keyref") == os.path.abspath("test")


def test_check_filepaths_empty():
    schema = PathSchemaBase()
    edit = EditableSchema(schema)
    param = Parameter("[dir]")
    edit.insert("directory", param)

    assert schema.check_filepaths() is True


def test_check_filepaths_found():
    schema = PathSchemaBase()
    edit = EditableSchema(schema)
    param = Parameter("[dir]")
    edit.insert("directory", param)

    os.makedirs("test0", exist_ok=True)

    assert schema.set("directory", "test0")

    assert schema.check_filepaths() is True


def test_check_filepaths_not_found_no_logger():
    schema = PathSchemaBase()
    edit = EditableSchema(schema)
    param = Parameter("[dir]")
    edit.insert("directory", param)

    assert schema.set("directory", "test0")

    assert schema.check_filepaths() is False


def test_check_filepaths_not_found_logger(caplog):
    schema = PathSchemaBase()
    edit = EditableSchema(schema)
    param = Parameter("[dir]")
    edit.insert("directory", param)

    assert schema.set("directory", "test0")

    with patch("logging.Logger.getChild") as child_logger:
        logger = logging.getLogger()
        child_logger.return_value = logger
        logger.setLevel(logging.INFO)

        assert schema.check_filepaths() is False
    child_logger.assert_called()
    assert "Parameter [directory] path test0 is invalid" in caplog.text


def test_check_filepaths_cwd(monkeypatch):
    class Test(PathSchemaSimpleBase):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("dir", Parameter("dir"))

    test = Project(Design("testdesign"))
    EditableSchema(test).insert("test", Test())
    monkeypatch.setattr(test, "_Project__cwd", "cwd")

    assert test.set("test", "dir", "test")

    os.makedirs("cwd/test", exist_ok=True)

    assert test.get("test", field="schema").check_filepaths() is True


def test_check_filepaths_collectiondir():
    class Test(Project):
        def __init__(self):
            super().__init__(Design("testdesign"))

            t = PathSchemaBase()
            schema = EditableSchema(t)
            schema.insert("dir", Parameter("dir"))

            schema = EditableSchema(self)
            schema.insert("test", t)

    test = Test()
    assert test.set("test", "dir", "test")

    collected_path = PathNodeValue.generate_hashed_collection_path("test", None)
    os.makedirs(os.path.join("collect", collected_path), exist_ok=True)

    with patch("siliconcompiler.schema_support.pathschema.collectiondir") as collect:
        collect.return_value = os.path.abspath("collect")
        assert test.get("test", field="schema").check_filepaths() is True
        collect.assert_called_once()


def test_active_dataroot():
    schema = PathSchema()

    schema.set_dataroot("testpack", __file__)

    assert schema._get_active(None) is None
    with schema.active_dataroot("testpack"):
        assert schema._get_active(None) == {
            "dataroot": "testpack"
        }
        assert schema._get_active("dataroot") == "testpack"
    assert schema._get_active(None) is None


def test_active_dataroot_missing():
    schema = PathSchema()

    assert schema._get_active(None) is None
    with pytest.raises(ValueError, match=r"^testpack is not a recognized dataroot$"):
        with schema.active_dataroot("testpack"):
            pass
    assert schema._get_active(None) is None


def test_active_dataroot_no_root():
    schema = PathSchema()
    EditableSchema(schema).remove("dataroot")

    assert schema._get_active(None) is None
    with pytest.raises(ValueError, match=r"^testpack is not a recognized dataroot$"):
        with schema.active_dataroot("testpack"):
            pass
    assert schema._get_active(None) is None


def test_simple_find_files():
    class Test(PathSchema, PathSchemaSimpleBase):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("file", Parameter("file"))

    test = Test()
    test.set_dataroot("testsource", "file://.")
    param = test.set("file", "test.txt")
    param.set("testsource", field="dataroot")

    with open("test.txt", "w") as f:
        f.write("test")

    assert test.find_files("file") == os.path.abspath("test.txt")


def test_simple_find_files_no_source():
    class Test(PathSchemaSimpleBase):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("file", Parameter("file"))

    test = Test()
    param = test.set("file", "test.txt")
    param.set("testsource", field="dataroot")

    with pytest.raises(ValueError,
                       match=r"^Resolver for testsource not provided: \[file\]$"):
        test.find_files("file")


def test_simple_find_files_dir():
    class Test(PathSchema, PathSchemaSimpleBase):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("dir", Parameter("dir"))

    test = Test()
    test.set_dataroot("testsource", "file://.")
    param = test.set("dir", "test")
    param.set("testsource", field="dataroot")

    os.makedirs("test", exist_ok=True)

    assert test.find_files("dir") == os.path.abspath("test")


def test_simple_find_files_no_sources():
    class Test(PathSchemaSimpleBase):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("dir", Parameter("dir"))

    test = Test()
    assert test.set("dir", "test")

    os.makedirs("test", exist_ok=True)

    assert test.find_files("dir") == os.path.abspath("test")


def test_simple_find_files_cwd(monkeypatch):
    class Test(PathSchemaSimpleBase):
        def __init__(self):
            super().__init__()

            schema = EditableSchema(self)
            schema.insert("dir", Parameter("dir"))

    test = Project(Design("testdesign"))
    EditableSchema(test).insert("test", Test())
    monkeypatch.setattr(test, "_Project__cwd", "cwd")

    assert test.set("test", "dir", "test")

    os.makedirs("cwd/test", exist_ok=True)

    assert test.find_files("test", "dir") == os.path.abspath("cwd/test")


def test_simple_find_files_collectiondir():
    class Test(Project):
        def __init__(self):
            super().__init__(Design("testdesign"))

            t = PathSchemaSimpleBase()
            schema = EditableSchema(t)
            schema.insert("dir", Parameter("dir"))

            schema = EditableSchema(self)
            schema.insert("test", t)

    test = Test()
    assert test.set("test", "dir", "test")

    collected_path = PathNodeValue.generate_hashed_collection_path("test", None)
    os.makedirs(os.path.join("collect", collected_path), exist_ok=True)

    with patch("siliconcompiler.schema_support.pathschema.collectiondir") as collect:
        collect.return_value = os.path.abspath("collect")
        assert test.find_files("test", "dir") == \
            os.path.abspath(os.path.join("collect", collected_path))
        collect.assert_called_once()


def test_hash_files_file():
    schema = PathSchemaBase()
    edit = EditableSchema(schema)
    param = Parameter("file")
    edit.insert("file", param)

    with open("testfile.txt", "w") as f:
        f.write("test")

    assert schema.set("file", "testfile.txt")

    assert schema.hash_files("file") == \
        "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"


def test_hash_files_list_file():
    schema = PathSchemaBase()
    edit = EditableSchema(schema)
    param = Parameter("[file]")
    edit.insert("file", param)

    with open("testfile0.txt", "w") as f:
        f.write("test0")

    with open("testfile1.txt", "w") as f:
        f.write("test1")

    assert schema.set("file", ["testfile0.txt", "testfile1.txt"])

    assert schema.hash_files("file") == \
        [
            "590c9f8430c7435807df8ba9a476e3f1295d46ef210f6efae2043a4c085a569e",
            "1b4f0e9851971998e732078544c96b36c3d01cedf7caa332359d6f1d83567014"
        ]


def test_hash_files_dir():
    schema = PathSchemaBase()
    edit = EditableSchema(schema)
    param = Parameter("dir")
    edit.insert("dir", param)

    Path("testpath").mkdir(exist_ok=True)

    with open("testpath/testfile.txt", "w") as f:
        f.write("test")

    assert schema.set("dir", "testpath")

    assert schema.hash_files("dir") == \
        "9c0dd6ba93aaedb852656d38e5cef7e69944c2d3e2db6961f3707f3d226c423e"


def test_hash_files_list_dir():
    schema = PathSchemaBase()
    edit = EditableSchema(schema)
    param = Parameter("[dir]")
    edit.insert("dir", param)

    Path("testpath0").mkdir(exist_ok=True)
    Path("testpath1").mkdir(exist_ok=True)

    with open("testpath0/testfile.txt", "w") as f:
        f.write("test0")

    with open("testpath1/testfile.txt", "w") as f:
        f.write("test1")

    assert schema.set("dir", ["testpath0", "testpath1"])

    assert schema.hash_files("dir") == \
        [
            "5867d9738e328dc1b0227f2bc1a6d9e6af99e2043a6d3e8693455f3047f6a9a1",
            "1677e24cac2b9659562f52e8d8c7ea9aca911adda1005631e708c2e5557b664a"
        ]


def test_get_active_dataroot_use_user():
    assert PathSchema()._get_active_dataroot("user") == "user"


@pytest.mark.parametrize("input", [None, ...])
def test_get_active_dataroot_use_none(input):
    assert PathSchema()._get_active_dataroot(input) is None


def test_get_active_dataroot_use_active():
    schema = PathSchema()
    schema.set_dataroot("active", "file://")

    with schema.active_dataroot("active"):
        assert schema._get_active_dataroot(None) == "active"


def test_get_active_dataroot_use_active_user():
    schema = PathSchema()
    schema.set_dataroot("active", "file://")

    with schema.active_dataroot("active"):
        assert schema._get_active_dataroot("user") == "user"


def test_get_active_dataroot_no_roots():
    schema = PathSchema()
    EditableSchema(schema).remove("dataroot")

    assert schema._get_active_dataroot(None) is None


def test_get_active_dataroot_use_defined():
    schema = PathSchema()
    schema.set_dataroot("defined", "file://")

    assert schema._get_active_dataroot(None) == "defined"


def test_get_active_dataroot_multiple_defined():
    schema = PathSchema()
    schema.set_dataroot("defined0", "file://")
    schema.set_dataroot("defined1", "file://")

    with pytest.raises(ValueError,
                       match=r"^dataroot must be specified, multiple are defined: "
                             r"defined0, defined1$"):
        schema._get_active_dataroot(None)


def test_dataroot_section_normal():
    schema_base = PathSchema()

    assert schema_base._dataroot_section() is schema_base


def test_dataroot_section_above():
    schema = PathSchema()
    EditableSchema(schema).remove("dataroot")

    schema_base = PathSchema()
    EditableSchema(schema_base).insert("test", schema)

    assert schema._dataroot_section() is schema_base


def test_dataroot_section_not_above():
    schema = PathSchema()
    schema_base = PathSchema()
    EditableSchema(schema_base).insert("test", schema)

    assert schema._dataroot_section() is schema


def test_dataroot_section_above_active_at_base():
    schema = PathSchema()
    EditableSchema(schema).remove("dataroot")
    EditableSchema(schema).insert("nothing", Parameter("str"))

    schema_base = PathSchema()
    EditableSchema(schema_base).insert("test", schema)
    schema_base.set_dataroot("testroot", __file__)

    with schema_base.active_dataroot("testroot"):
        assert schema_base._get_active("dataroot") == "testroot"
        assert schema._get_active("dataroot") == "testroot"


def test_dataroot_section_above_active_at_leaf():
    schema = PathSchema()
    EditableSchema(schema).remove("dataroot")

    schema_base = PathSchema()
    EditableSchema(schema_base).insert("test", schema)
    schema_base.set_dataroot("testroot", __file__)

    with schema.active_dataroot("testroot"):
        assert schema_base._get_active("dataroot") is None
        assert schema._get_active("dataroot") == "testroot"


def test_find_files_dataroot_resolvers_no_roots():
    schema = PathSchema()

    assert schema._find_files_dataroot_resolvers() == {}


def test_find_files_dataroot_resolvers_getresolvers():
    schema = PathSchema()
    schema.set_dataroot("test", "file://.")

    resolvers = schema._find_files_dataroot_resolvers()
    assert list(resolvers) == ["test"]
    assert callable(resolvers["test"])
    assert resolvers["test"]() == os.path.abspath(".")


def test_find_files_dataroot_resolvers_getresolvers_as_resolver():
    schema = PathSchema()
    schema.set_dataroot("test", "file://.")

    resolvers = schema._find_files_dataroot_resolvers(True)
    assert list(resolvers) == ["test"]
    assert isinstance(resolvers["test"], FileResolver)
    assert resolvers["test"].source == "file://" + os.path.join(os.path.abspath("."), ".")
