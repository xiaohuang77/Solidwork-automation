"""Offline coverage of editable SolidWorks features, including SW 2021 BaseBody."""
from types import SimpleNamespace as NS

import pytest

from scripts import sw_native_features as native
from scripts import sw_document_data as data
from scripts.sw_edit import feature_dimensions


def test_axis_has_no_dependency_on_axial_position_or_sign():
    def face(radius, y=0):
        return NS(GetSurface=NS(IsCylinder=True, CylinderParams=(.022, y, 0, -1., 0., 0., radius)))
    one = face(.00325)
    body = NS(GetFaces=[one, face(.020), face(.00325, .072)])
    model = NS(GetBodies2=lambda *_: [body])
    assert native.cylinder_face(model, [0, 0, 0], [2, 0, 0], 3.25) is one
    body.GetFaces.append(face(.00325))
    for direction, radius in [([1, 0, 0], 3.25), ([0, 0, 0], 3.25), ([0, 1, 0], 3.25),
                              ([1, 0, 0], float("nan"))]:
        with pytest.raises(ValueError):
            native.cylinder_face(model, [0, 0, 0], direction, radius)


@pytest.mark.parametrize("ring", [
    [(0, 0), (1, 1), (0, 1), (1, 0)], [(0, 0), (1, 0), (2, 0)],
    [(0, 0), (0, 1), (1, 1), (0, 0)], [(0, 0), (0, 1), (float("inf"), 1)]
])
def test_invalid_loft_profile(ring):
    with pytest.raises(ValueError):
        native._winding(ring)


def test_base_body_is_reported_without_guessing_source(monkeypatch):
    f = NS(Name="输入1", GetTypeName2="BaseBody", GetNextFeature=None)
    model = NS(GetType=1, FirstFeature=f, GetBodies2=lambda *_: [object()])
    monkeypatch.setattr(native, "inspect_model_sketches", lambda _: {"sketches": [], "status": "review_required"})
    report = native.inspect_editability(model)
    assert report["base_body_features"] == ["输入1"] and report["import_features"] == []
    assert report["notes"] and report["total"] == 0 and report["solid_bodies"] == 1


@pytest.mark.parametrize("kind,raw,key,expected", [
    (0, .072, "value_mm", 72), (1, 6.283185307179586, "value_deg", 360),
    (2, 12, "value", 12), (88, 123, "system_value", 123), (None, 8, "system_value", 8)
])
def test_dimension_units_and_write_guard(kind, raw, key, expected):
    model = NS(Parameter=lambda name: NS(GetType=kind, SystemValue=raw))
    f = NS(Name="阵列", GetTypeName2="CirPattern",
           GetFirstDisplayDimension=NS(GetNameForSelection="D1@阵列"), GetNextDisplayDimension=lambda _: None)
    d = feature_dimensions(model, f)[0]
    assert d[key] == expected
    if kind != 0:
        assert d["value_mm"] is None
        with pytest.raises(ValueError):
            data.update_dimension_mm(model, "D1@阵列", 3)


def test_no_save_if_rebuild_reverts_value(monkeypatch):
    parameter = NS(GetType=0, SystemValue=.072, SetSystemValue3=lambda *_: 0)
    model = NS(Parameter=lambda name: parameter, EditRebuild3=True)
    monkeypatch.setattr(data, "save_document", lambda _: pytest.fail("must not save"))
    result = data.update_dimension_mm(model, "D1@杆身", 73, save=True)
    assert not result["success"] and not result["value_verified"] and not result["save_success"]


class Manager:
    LinkToFile = False

    def __init__(self):
        self.rows = ['"Old@Hole" = "A@Pitch"']

    def GetCount(self):
        return len(self.rows)

    def Equation(self, i):
        return self.rows[i]

    def Add2(self, i, text, solve):
        if "Bad@Tip" in text:
            return -1
        self.rows.append(text)
        return len(self.rows)-1

    def Delete(self, i):
        self.rows.pop(i)
        return 0

    def EvaluateAll(self):
        return -1


def part():
    values = {"A@Pitch": .072, "B@Root": .0095, "C@Tip": .0815, "Bad@Tip": .072}
    def param(key):
        return NS(GetType=0, FullName=key+"@Link.Part", SystemValue=values[key])
    return NS(GetType=1, IsOpenedReadOnly=False, SketchManager=NS(ActiveSketch=None),
              GetEquationMgr=Manager(), GetConfigurationNames=["默认"], Parameter=param,
              ForceRebuild3=lambda _: True)


def test_link_preserves_nominal_size_and_rejects_duplicate():
    m = part()
    row = dict(target="C@Tip", source="B@Root", add_dimension="A@Pitch")
    result = native.link_dimensions(m, [row])
    assert result["equations"] == ['"C@Tip" = "B@Root" + "A@Pitch"']
    with pytest.raises(ValueError):
        native.link_dimensions(m, [row])
    assert m.GetEquationMgr.GetCount() == 2


def test_rollback_removes_only_current_batch():
    m = part()
    before = m.GetEquationMgr.rows.copy()
    with pytest.raises(RuntimeError, match="已核对原方程式"):
        native.link_dimensions(m, [dict(target="C@Tip", source="A@Pitch", offset_mm=9.5),
                                   dict(target="Bad@Tip", source="A@Pitch")])
    assert m.GetEquationMgr.rows == before


@pytest.mark.parametrize("src,delta", [
    ("C@Tip", 0), ("A@Pitch", 0), ('A@Pitch" + "C@Tip', 0), ("A@Pitch", float("nan"))
])
def test_reject_invalid_links_before_write(src, delta):
    m = part()
    with pytest.raises(ValueError):
        native.link_dimensions(m, [dict(target="C@Tip", source=src, offset_mm=delta)])
    assert m.GetEquationMgr.GetCount() == 1
