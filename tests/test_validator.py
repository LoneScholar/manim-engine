"""Tests for the static validator. Runs without manim or an API key."""

import pytest
from engine.validator import validate_manim_code, ValidationError, SCENE_CLASS_NAME


GOOD = f"""
from manim import *

class {SCENE_CLASS_NAME}(Scene):
    def construct(self):
        self.play(Write(Text("hi")))
        self.wait(1)
"""

NO_IMPORT = """
class GeneratedScene(Scene):
    def construct(self):
        pass
"""

BAD_SYNTAX = """
from manim import *
class GeneratedScene(Scene)
    def construct(self):
        pass
"""

BANNED = """
from manim import *
from manim_physics import *
class GeneratedScene(Scene):
    def construct(self):
        pass
"""

NO_CONSTRUCT = """
from manim import *
class GeneratedScene(Scene):
    pass
"""

EXTERNAL_FILE = """
from manim import *
class GeneratedScene(Scene):
    def construct(self):
        img = ImageMobject("foo.png")
"""

DIFFERENT_NAME = """
from manim import *
class MyScene(Scene):
    def construct(self):
        self.wait(1)
"""


def test_good_code_passes():
    report = validate_manim_code(GOOD)
    assert report.ok
    assert report.scene_class == SCENE_CLASS_NAME


def test_missing_import_fails():
    with pytest.raises(ValidationError, match="manim"):
        validate_manim_code(NO_IMPORT)


def test_syntax_error_fails():
    with pytest.raises(ValidationError, match="syntax"):
        validate_manim_code(BAD_SYNTAX)


def test_banned_import_fails():
    with pytest.raises(ValidationError, match="banned import"):
        validate_manim_code(BANNED)


def test_missing_construct_fails():
    with pytest.raises(ValidationError, match="construct"):
        validate_manim_code(NO_CONSTRUCT)


def test_external_file_fails():
    with pytest.raises(ValidationError, match="ImageMobject"):
        validate_manim_code(EXTERNAL_FILE)


def test_renames_scene_class_via_issue():
    report = validate_manim_code(DIFFERENT_NAME)
    assert report.ok
    assert report.scene_class == "MyScene"
    assert any("rename" in i for i in report.issues)
