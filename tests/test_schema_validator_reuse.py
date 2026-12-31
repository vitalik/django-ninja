"""
Pydantic reuses the compiled validator of a nested schema instead of compiling the
schema again for every model that contains it (#1444). The root validator of a reused
schema runs twice for the same object, which must not be noticeable.
"""

import pickle
from types import SimpleNamespace
from typing import Optional, Union

import pytest
from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationError,
    create_model,
    model_validator,
)

from ninja import Schema
from ninja.schema import DjangoGetter, _allow_reuse, pydantic_version

calls = []


@pytest.fixture(autouse=True)
def clear_calls():
    calls.clear()


class Tag(Schema):
    name: str


class Author(Schema):
    tag: Tag


class Publisher(Schema):
    name: str


class Book(Schema):
    author: Author
    publisher: Optional[Publisher] = None


class LabeledBook(Book):
    label: str = ""

    @staticmethod
    def resolve_label(obj, context):
        calls.append((obj, context))
        return obj["author"]["tag"]["name"].upper()


class Shelf(Schema):
    books: list[LabeledBook]


class Note(Schema):
    text: str

    @staticmethod
    def resolve_text(obj, context):
        return context


BOOK = {"author": {"tag": {"name": "a"}}, "publisher": {"name": "b"}}


def reuses(schema):
    return "Prebuilt" in repr(schema.__pydantic_validator__)


@pytest.mark.skipif(
    pydantic_version < [2, 11], reason="pydantic does not reuse validators"
)
@pytest.mark.parametrize(
    "nested, reused",
    [
        ([Tag, Publisher], False),
        ([Author], False),
        ([Tag, Tag, Tag, Author], False),
        ([Tag, Publisher, Note], True),
        ([Publisher, Author], True),
        ([Tag, Tag, Publisher, Note], True),
    ],
)
def test_only_small_schemas_are_compiled_again(nested, reused):
    fields = {f"field_{i}": (list[model], ...) for i, model in enumerate(nested)}
    child = create_model("Child", __base__=Schema, **fields)
    parent = create_model("Parent", __base__=Schema, child=(child, ...))

    assert reuses(parent) is reused


def test_resolver_runs_once_with_the_original_object():
    books = [BOOK, {"author": {"tag": {"name": "c"}}}]
    context = {"key": "value"}

    shelf = Shelf.model_validate({"books": books}, context=context)

    assert [book.label for book in shelf.books] == ["A", "C"]
    assert calls == [(books[0], context), (books[1], context)]


def test_resolver_of_recursive_schema_gets_the_original_object():
    class Node(Schema):
        name: str
        label: str = ""
        children: list["Node"] = []

        @staticmethod
        def resolve_label(obj):
            return obj["name"].upper()

    class Tree(Schema):
        root: Node

    tree = Tree.model_validate({"root": {"name": "a", "children": [{"name": "b"}]}})

    assert tree.root.label == "A"
    assert tree.root.children[0].label == "B"


def test_recursive_schema_accepts_objects():
    "This was a TemplateSyntaxError with pydantic 2.11"

    class Node(Schema):
        name: str
        children: list["Node"] = []

    class Tree(Schema):
        root: Node

    child = SimpleNamespace(name="b", children=[])
    tree = Tree(root=SimpleNamespace(name="a", children=[child]))

    assert tree.root.children[0].name == "b"


@pytest.mark.parametrize("schema, context", [(Note, "old"), (Tag, "new")])
def test_getter_for_something_else_is_not_a_second_run(schema, context):
    getter = DjangoGetter({}, schema, context)

    assert Note.model_validate(getter, context="new").text == "new"


def test_unset_fields_of_an_instance_stay_unset():
    class Parent(Schema):
        book: Book

    parent = Parent(book=Book(author=BOOK["author"]))

    assert parent.model_dump(exclude_unset=True) == {"book": {"author": BOOK["author"]}}


@pytest.mark.parametrize("schema_first", [True, False])
@pytest.mark.parametrize("mode", ["before", "after", "wrap"])
def test_own_model_validator_runs_once(mode, schema_first):
    def before(cls, values):
        calls.append(mode)
        return values

    def after(self):
        calls.append(mode)
        return self

    def wrap(cls, values, handler):
        calls.append(mode)
        return handler(values)

    function = {
        "before": classmethod(before),
        "after": after,
        "wrap": classmethod(wrap),
    }

    class Mixin(BaseModel):
        check = model_validator(mode=mode)(function[mode])

    class Child(*((Book, Mixin) if schema_first else (Mixin, Book))):
        pass

    class Parent(Schema):
        child: Child

    Parent.model_validate({"child": BOOK})

    assert calls == [mode]


def test_own_root_validator_runs_once():
    class Child(Book):
        @model_validator(mode="wrap")
        @classmethod
        def _run_root_validator(cls, values, handler, info):
            calls.append(values)
            return handler(values)

    class Parent(Schema):
        child: Child

    Parent.model_validate({"child": BOOK})

    assert calls == [BOOK]


@pytest.mark.parametrize(
    "config", [ConfigDict(extra="forbid"), ConfigDict(validate_assignment=True)]
)
def test_schema_that_validates_its_input_first_is_not_reused(config):
    class Child(Book):
        model_config = config

    class Parent(Schema):
        child: Child

    assert not reuses(Parent)


def test_validator_can_check_an_assignment():
    validator = Book.__pydantic_validator__

    with pytest.raises(ValidationError) as error:
        validator.validate_assignment(Book(**BOOK), "publisher", {"name": 1})

    assert [e["loc"] for e in error.value.errors()] == [("publisher", "name")]


@pytest.mark.skipif(pydantic_version < [2, 11], reason="Pydantic does not reuse yet")
def test_validator_can_be_pickled():
    validator = pickle.loads(pickle.dumps(Book.__pydantic_validator__))

    assert validator.validate_python(BOOK) == Book(**BOOK)


def test_schema_that_is_completed_later():
    class Child(Book):
        later: "Later"

    class Later(Schema):
        name: str

    Child.model_rebuild()

    assert Child.model_validate({**BOOK, "later": {"name": "c"}}).later.name == "c"


def test_validator_of_a_pydantic_plugin_is_kept():
    class Child(Book):
        pass

    Child.__pydantic_validator__ = plugin_validator = object()
    _allow_reuse(Child)

    assert Child.__pydantic_validator__ is plugin_validator


def test_errors_follow_the_config():
    class Child(Book):
        model_config = ConfigDict(title="Nice title", hide_input_in_errors=True)

    with pytest.raises(ValidationError) as error:
        Child.model_validate({})

    assert error.value.title == "Nice title"
    assert "input_value" not in str(error.value)


def test_error_location_in_a_union():
    class Parent(Schema):
        value: Union[Book, Tag]
        other: Optional[Book] = None

    with pytest.raises(ValidationError) as error:
        Parent.model_validate({"value": {}, "other": {"author": {}}})

    assert {e["loc"] for e in error.value.errors()} == {
        ("value", "function-wrap[_run_root_validator()]", "author"),
        ("value", "function-wrap[_run_root_validator()]", "name"),
        ("other", "author", "tag"),
    }
