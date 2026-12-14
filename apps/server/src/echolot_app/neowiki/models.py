"""NeoWiki's wire format, as its REST API v0 answers (NeoWiki 0.1.1), checked where it enters.

NeoWiki's API is pre-1.0 and may change without notice (docs/PLAN.md 12h). Everything the app
reads from it passes through these models, so that a change of shape fails here, with a clear
message, and not deep in an import or a write-back. Reads are lenient about what the app does not
use (unknown fields are ignored, unknown property types kept as they are); values of the types
the app knows must have their documented shape.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Severity = Literal["error", "warning"]

# property types whose value is a list of strings (select: option ids)
STRING_LIST_TYPES = frozenset({"text", "url", "select", "date", "dateTime", "edtf"})


class _Wire(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class Relation(_Wire):
    """One value of a relation Statement: the target Subject, and NeoWiki's own ID for the link
    (left out when writing a new one: NeoWiki makes it)."""

    id: str | None = None
    target: str


class MonolingualText(_Wire):
    text: str
    language: str


class Statement(_Wire):
    """A property's value on a Subject: ``{"propertyType": ..., "value": ...}``."""

    property_type: str = Field(alias="propertyType")
    value: Any

    @model_validator(mode="after")
    def _check_value(self) -> Statement:
        kind, value = self.property_type, self.value
        if kind in STRING_LIST_TYPES:
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"a {kind} value must be a list of strings")
        elif kind == "number":
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValueError("a number value must be a number")
        elif kind == "boolean":
            if not isinstance(value, bool):
                raise ValueError("a boolean value must be true or false")
        elif kind == "relation":
            if not isinstance(value, list):
                raise ValueError("a relation value must be a list of relations")
            self.value = [Relation.model_validate(v) for v in value]
        elif kind == "monolingualText":
            if not isinstance(value, list):
                raise ValueError("a monolingualText value must be a list")
            self.value = [MonolingualText.model_validate(v) for v in value]
        return self

    @classmethod
    def of(cls, property_type: str, value: Any) -> Statement:
        return cls.model_validate({"propertyType": property_type, "value": value})

    def relations(self) -> list[Relation]:
        return list(self.value) if self.property_type == "relation" else []

    def wire(self) -> dict[str, Any]:
        """The Statement as NeoWiki takes it in a request."""
        return self.model_dump(by_alias=True, exclude_none=True)


class SubjectRef(_Wire):
    id: str
    display_name: str | None = Field(None, alias="displayName")
    schema_name: str | None = Field(None, alias="schema")


def _schema_name(value: Any) -> Any:
    # a Subject's Schema is its name, or {"source", "name"} for a Schema from another source
    if isinstance(value, dict) and "name" in value:
        return value["name"]
    return value


class Subject(_Wire):
    id: str
    label: str | None = None
    display_name: str | None = Field(None, alias="displayName")
    schema_name: str = Field(alias="schema")
    statements: dict[str, Statement] = Field(default_factory=dict)
    page_id: int | None = Field(None, alias="pageId")
    page_title: str | None = Field(None, alias="pageTitle")
    # set on a dependent Subject: the Subject whose page it lives on and that points at it
    host_subject: SubjectRef | None = Field(None, alias="hostSubject")

    normalize_schema = field_validator("schema_name", mode="before")(_schema_name)


class SubjectSummary(_Wire):
    """One entry of ``GET subjects``: enough to find the Subject and its page."""

    id: str
    display_name: str | None = Field(None, alias="displayName")
    schema_name: str = Field(alias="schema")
    page_id: int = Field(alias="pageId")
    page_title: str = Field(alias="pageTitle")
    last_edited: str | None = Field(None, alias="lastEdited")

    normalize_schema = field_validator("schema_name", mode="before")(_schema_name)


class SubjectList(_Wire):
    subjects: list[SubjectSummary]
    next_cursor: str | None = Field(None, alias="nextCursor")


class PageSubjects(_Wire):
    """All Subjects on one page: its main Subject and the others, dependent ones included."""

    page_id: int = Field(alias="pageId")
    main_subject_id: str | None = Field(None, alias="mainSubjectId")
    subjects: dict[str, Subject] = Field(default_factory=dict)

    def dependents_of(self, subject_id: str) -> list[Subject]:
        return [
            s
            for s in self.subjects.values()
            if s.host_subject is not None and s.host_subject.id == subject_id
        ]


class Constraint(_Wire):
    """A Schema constraint: a bare value in the Schema means severity ``warning``."""

    value: Any
    severity: Severity = "warning"


def _constraint(value: Any) -> Any:
    if value is None or isinstance(value, Constraint):
        return value
    if isinstance(value, dict) and "value" in value:
        return value
    return {"value": value}


class SelectOption(_Wire):
    id: str
    label: str | None = None


class PropertyDefinition(_Wire):
    type: str
    description: str | None = None
    required: Constraint | None = None
    multiple: Constraint | None = None
    unique_items: Constraint | None = Field(None, alias="uniqueItems")
    min_length: Constraint | None = Field(None, alias="minLength")
    max_length: Constraint | None = Field(None, alias="maxLength")
    minimum: Constraint | None = None
    maximum: Constraint | None = None
    options: list[SelectOption] = Field(default_factory=list)
    target_schemas: list[str] = Field(default_factory=list, alias="targetSchemas")
    default: Any = None

    parse_constraints = field_validator(
        "required",
        "multiple",
        "unique_items",
        "min_length",
        "max_length",
        "minimum",
        "maximum",
        mode="before",
    )(_constraint)

    @field_validator("options", mode="before")
    @classmethod
    def _options(cls, value: Any) -> Any:
        # options may come as a constraint, {"value": [...], "severity": ...}: the list counts
        if isinstance(value, dict) and "value" in value:
            return value["value"]
        return value or []

    @property
    def is_required(self) -> bool:
        return bool(self.required and self.required.value)

    @property
    def is_multiple(self) -> bool:
        return bool(self.multiple and self.multiple.value)


class Schema(_Wire):
    description: str | None = None
    subjects_are_dependent: bool = Field(False, alias="subjectsAreDependent")
    subjects_are_controlled: bool = Field(False, alias="subjectsAreControlled")
    property_definitions: dict[str, PropertyDefinition] = Field(
        default_factory=dict, alias="propertyDefinitions"
    )


class Violation(_Wire):
    """One problem NeoWiki finds with a Subject; ``valuePartIndex`` points into a list value."""

    property_name: str | None = Field(None, alias="propertyName")
    code: str
    args: list[Any] = Field(default_factory=list)
    severity: Severity = "warning"
    value_part_index: int | None = Field(None, alias="valuePartIndex")


class WriteResult(_Wire):
    """NeoWiki's answer to a write: the Subject as stored and what it finds wrong with it.

    NeoWiki 0.1.1 stores a write even when it reports error-severity violations, unless the wiki
    sets ``$wgNeoWikiEnforceValidation``; its answers carry no revision.
    """

    status: str
    subject_id: str | None = Field(None, alias="subjectId")
    violations: list[Violation] = Field(default_factory=list)
    subject: Subject | None = None


class SubjectLabel(_Wire):
    """One answer of ``GET subject-labels``: a record found by its name."""

    id: str
    label: str | None = None
    page_title: str | None = Field(None, alias="pageTitle")


class CreatedSubject(_Wire):
    """NeoWiki's answer to creating a record on a page of its own (``POST subjects``)."""

    status: str
    subject_id: str = Field(alias="subjectId")
    page_id: int | None = Field(None, alias="pageId")
    page_title: str | None = Field(None, alias="pageTitle")
    violations: list[Violation] = Field(default_factory=list)
