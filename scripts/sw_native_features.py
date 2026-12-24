"""Native SolidWorks editable part helpers. All public lengths are in millimetres."""
from __future__ import annotations

import math
import re
from collections import Counter

try:
    from .sw_connect import get_com_member as get
    from .sw_edit import iter_features, list_dimensions, feature_dimensions
    from .sw_sketch_quality import fully_define_sketch, inspect_model_sketches
except ImportError:
    from sw_connect import get_com_member as get
    from sw_edit import iter_features, list_dimensions, feature_dimensions
    from sw_sketch_quality import fully_define_sketch, inspect_model_sketches


def _part(model, write=False):
    if get(model, "GetType") != 1:
        raise ValueError("仅支持零件文档")
    if write and (get(model, "IsOpenedReadOnly") or get(model.SketchManager, "ActiveSketch") is not None):
        raise ValueError("请使用可写零件并先退出草图编辑")


def _equations(mgr):
    return [str(get(mgr, "Equation", i)) for i in range(get(mgr, "GetCount"))]


def _lhs(equation):
    return equation.partition("=")[0].strip().strip('"')


def inspect_editability(model, limit=200):
    """Read evidence, not a verdict that every size can be edited."""
    _part(model)
    types = Counter()
    imports, base_bodies = [], []
    for f in iter_features(model):
        kind = str(get(f, "GetTypeName2"))
        types[kind] += 1
        if kind == "BaseBody":
            base_bodies.append(str(get(f, "Name")))
        if kind.lower() in {"imported", "import", "importedsurface", "importedbody"}:
            imports.append(str(get(f, "Name")))
    dims = list_dimensions(model, limit=limit)
    quality = inspect_model_sketches(model)
    notes = []
    linked = None
    try:
        linked = [_lhs(eq) for eq in _equations(get(model, "GetEquationMgr")) if "@" in _lhs(eq)]
    except Exception as exc:
        notes.append(f"方程式未能回读，需复查。{exc}")
    if not dims["dimensions"]:
        notes.append("未读到显示尺寸。结合特征类型、草图和配置检查，不能只凭零尺寸判断导入件。")
    if base_bodies:
        notes.append("BaseBody 可能是导入或派生基体。请核对来源和父级引用，再决定是否重建。")
    if imports:
        notes.append("存在导入特征，请核对其上游来源和可复用的后续特征。")
    if dims["truncated"]:
        notes.append("尺寸列表已截断，请提高 limit。")
    if quality["status"] != "pass":
        notes.append("草图证据不足或未完全定义，请查看 sketches。")
    return {"status": "ok", "solid_bodies": len(model.GetBodies2(0, False) or ()),
            "feature_types": dict(types), "import_features": imports, "base_body_features": base_bodies,
            "sketch_quality": quality["status"], "sketches": quality["sketches"],
            "equation_targets": linked, "notes": notes, **dims}


def cylinder_face(model, point_mm, direction, radius_mm):
    """Find a unique cylindrical face by its infinite axis and radius, independent of axis sign."""
    p = tuple(float(v) for v in point_mm)
    v = tuple(float(t) for t in direction)
    if (len(p) != 3 or len(v) != 3 or not all(map(math.isfinite, (*p, *v, radius_mm)))
            or radius_mm <= 0 or not 1e-9 < math.hypot(*v) < math.inf):
        raise ValueError("无效的轴上一点、轴向或圆柱半径")
    unit = tuple(x / math.hypot(*v) for x in v)
    matches = []
    for body in model.GetBodies2(0, False) or ():
        for face in get(body, "GetFaces") or ():
            s = get(face, "GetSurface")
            if not get(s, "IsCylinder"):
                continue
            c = s.CylinderParams
            dot = sum(a*b for a, b in zip(unit, c[3:6]))
            if abs(abs(dot)-1) > 1e-10 or abs(c[6]*1000 - radius_mm) > 1e-4:
                continue
            delta = [x*1000 - y for x, y in zip(c[:3], p)]
            along = sum(a*b for a, b in zip(unit, delta))
            if math.dist(delta, [along*x for x in unit]) <= 1e-4:
                matches.append(face)
    if len(matches) != 1:
        raise ValueError(f"匹配到 {len(matches)} 个圆柱面，需要唯一匹配。可改用基准轴名。")
    return matches[0]


def _winding(points):
    """Strictly convex closed ring, no repeated endpoint, crossing or collinear edges."""
    if not 3 <= len(points) <= 32 or any(len(p) != 2 for p in points):
        raise ValueError("每个截面需 3 至 32 个二维顶点")
    if not all(math.isfinite(c) and abs(c) <= 100000 for p in points for c in p):
        raise ValueError("坐标无效或超过支持范围")
    signs = set()
    for i, (x, y) in enumerate(points):
        j = (i+1) % len(points)
        u, v = points[j]
        for k, (a, b) in enumerate(points):
            if k in (i, j):
                continue
            cross = (u-x)*(b-y) - (v-y)*(a-x)
            if abs(cross) < 1e-8:
                raise ValueError("截面有重合或共线顶点")
            signs.add(cross > 0)
    if len(signs) != 1:
        raise ValueError("仅支持无自交的凸多边形")
    return signs.pop()


def _name(feature, name):
    if feature is None:
        raise RuntimeError(f"未创建 {name}")
    feature.Name = name
    if feature.Name != name:
        raise RuntimeError(f"特征命名失败 {name}")
    return feature


def _profile(model, base, offset, vertices, name):
    model.ClearSelection2(True)
    plane = base
    if offset:
        if not base.Select2(False, 0):
            raise RuntimeError("无法选择基准面")
        ref = model.FeatureManager.InsertRefPlane(8 | (256 if offset < 0 else 0),
                                                  abs(offset)/1000, 0, 0., 0, 0.)
        plane = model.FeatureByPositionReverse(0)
        if ref is None or plane is None or get(plane, "GetTypeName2") != "RefPlane":
            raise RuntimeError("创建偏置基准面失败")
        _name(plane, name+"面")
        if not plane.Select2(False, 0):
            raise RuntimeError("无法选择偏置基准面")
        get(model, "BlankRefGeom")
    model.ClearSelection2(True)
    if not plane.Select2(False, 0):
        raise RuntimeError("无法选择截面草图平面")
    sm = model.SketchManager
    sm.InsertSketch(True)
    if get(sm, "ActiveSketch") is None:
        raise RuntimeError("无法进入截面草图")
    try:
        old_db, old_display = sm.AddToDB, sm.DisplayWhenAdded
        try:
            sm.AddToDB = True
            sm.DisplayWhenAdded = False
            for i, (x, y) in enumerate(vertices):
                u, v = vertices[(i+1) % len(vertices)]
                if sm.CreateLine(x/1000, y/1000, 0., u/1000, v/1000, 0.) is None:
                    raise RuntimeError("截面线段创建失败")
        finally:
            sm.DisplayWhenAdded = old_display
            sm.AddToDB = old_db
        quality = fully_define_sketch(model)
    finally:
        model.ClearSelection2(True)
        if get(sm, "ActiveSketch") is not None:
            sm.InsertSketch(True)
    feat = model.FeatureByPositionReverse(0)
    if feat is None or get(feat, "GetTypeName2") != "ProfileFeature":
        raise RuntimeError("未找到新建截面草图")
    old_name = feat.Name
    _name(feat, name)
    quality["dimension_names"] = [d.replace("@"+old_name, "@"+name) for d in quality["dimension_names"]]
    return feat, quality


def native_loft(model, name, plane, start_mm, end_mm, start_uv_mm, end_uv_mm):
    """Create a two-section merged boss on a single solid. Never save or delete features."""
    _part(model, True)
    if not re.fullmatch(r"[\w-]{1,60}", name):
        raise ValueError("名称只允许文字、数字、短横线及下划线")
    if not all(math.isfinite(v) and abs(v) <= 100000 for v in (start_mm, end_mm)) or abs(end_mm-start_mm) < .001:
        raise ValueError("两个偏置位置必须有效且相距至少 0.001 mm")
    if len(start_uv_mm) != len(end_uv_mm) or _winding(start_uv_mm) != _winding(end_uv_mm):
        raise ValueError("两截面须同点数、同绕向并按对应顶点排序")
    if len(model.GetBodies2(0, False) or ()) != 1:
        raise ValueError("新增合并凸台前应有一个实体")
    base = model.FeatureByName(plane)
    if base is None or get(base, "GetTypeName2") != "RefPlane":
        raise ValueError("请提供实际基准面名称")
    for suffix in ("", "起面", "止面", "起", "止"):
        if model.FeatureByName(name+suffix) is not None:
            raise ValueError("特征或截面名称已存在，请勿重复创建")
    try:
        a, qa = _profile(model, base, start_mm, start_uv_mm, name+"起")
        b, qb = _profile(model, base, end_mm, end_uv_mm, name+"止")
        model.ClearSelection2(True)
        if not a.Select2(False, 1) or not b.Select2(True, 1):
            raise RuntimeError("放样截面选择失败")
        # SW 2021, IFeatureManager.InsertProtrusionBlend2, both profiles use mark 1.
        loft = model.FeatureManager.InsertProtrusionBlend2(
            False, True, False, 1., 0, 0, 1., 1., False, False, False, 0., 0., 0, True, False, True, 0)
        _name(loft, name)
        if (not model.ForceRebuild3(False) or get(loft, "GetTypeName2") != "Blend"
                or len(model.GetBodies2(0, False) or ()) != 1):
            raise RuntimeError("未验证合并为单实体的原生放样")
        return {"status": "ok", "feature_name": name, "feature_type": "Blend",
                "profiles": [{"name": f.Name, "quality": q, "dimensions": [
                    d for d in feature_dimensions(model, f) if d["name"].endswith("@"+f.Name)]}
                    for f, q in [(a, qa), (b, qb)]]}
    except Exception as exc:
        raise RuntimeError(f"未保存，可能留下部分特征，请先检查特征树及撤销记录。{exc}") from exc
    finally:
        model.ClearSelection2(True)



def link_dimensions(model, links):
    """Link existing linear sizes without changing their nominal values or saving the file."""
    _part(model, True)
    mgr = get(model, "GetEquationMgr")
    if len(get(model, "GetConfigurationNames") or ()) != 1 or get(mgr, "LinkToFile"):
        raise ValueError("仅支持单配置且未链接外部方程式文件的零件")
    if not 1 <= len(links) <= 64:
        raise ValueError("一次应提供 1 至 64 条独立联动关系")
    existing = _equations(mgr)
    targets = {row["target"].casefold() for row in links}
    if len(targets) != len(links):
        raise ValueError("目标尺寸重复")
    referenced = {n.casefold() for eq in existing for n in re.findall(r'"([^"]+)"', eq)}
    if targets & referenced:
        raise ValueError("目标已被方程式引用，拒绝覆盖或引入循环依赖")
    expected = {}

    def size(key):
        if not re.fullmatch(r"[\w .-]{1,120}@[\w .-]{1,120}", key):
            raise ValueError("需要精确的本地尺寸名，不能包含表达式")
        dim = model.Parameter(key)
        if (dim is None or get(dim, "GetType") != 0 or
                not str(get(dim, "FullName")).startswith(key+"@")):
            raise ValueError(f"找不到对应的本地线性尺寸 {key}")
        value = float(dim.SystemValue) * 1000.
        if not math.isfinite(value):
            raise ValueError(f"无效尺寸 {key}")
        return value

    planned = []
    for row in links:
        target, source = row["target"], row["source"]
        extra = row.get("add_dimension")
        shift = float(row.get("offset_mm", 0.))
        terms = [source] + ([extra] if extra else [])
        if any(n.casefold() in targets for n in terms):
            raise ValueError("请分批按依赖顺序建立联动，禁止循环引用")
        if not math.isfinite(shift) or abs(shift) > 100000:
            raise ValueError("毫米偏置无效")
        current = size(target)
        wanted = sum(size(n) for n in terms) + shift
        if abs(current - wanted) > 1e-6:
            raise ValueError(f"{target} 现值与关系不符，拒绝改变几何。现值 {current:g}，计算值 {wanted:g} mm")
        expression = " + ".join(f'"{n}"' for n in terms)
        if shift:
            expression += (" + " if shift > 0 else " - ") + f"{abs(shift):.12f}".rstrip("0").rstrip(".") + "mm"
        planned.append(f'"{target}" = {expression}')
        expected[target] = current

    inserted = []
    try:
        for equation in planned:
            index = mgr.Add2(-1, equation, True)
            if index is None or index < 0:
                raise RuntimeError(f"方程式创建失败 {equation}")
            inserted.append(equation)
        get(mgr, "EvaluateAll")
        if not model.ForceRebuild3(False):
            raise RuntimeError("方程式重建失败")
        now = _equations(mgr)
        if len(now) != len(existing)+len(planned):
            raise RuntimeError("方程式数量异常")
        readback = [eq for eq in now if _lhs(eq) in expected]
        if len(readback) != len(planned) or set(map(_lhs, readback)) != set(expected):
            raise RuntimeError("联动目标回读失败")
        if any(abs(size(n)-v) > 1e-6 for n, v in expected.items()):
            raise RuntimeError("联动后尺寸超出预期")
        return {"status": "ok", "equations": readback, "values_mm": expected, "save_requested": False}
    except Exception as exc:
        # Only remove newly added equations still identifiable by exact text. Never use stale indices.
        try:
            for equation in reversed(inserted):
                rows = _equations(mgr)
                if rows.count(equation) != 1 or mgr.Delete(rows.index(equation)) != 0:
                    raise RuntimeError("无法确认本批新增方程式")
            if (not model.ForceRebuild3(False) or Counter(_equations(mgr)) != Counter(existing)
                    or any(abs(size(n)-v) > 1e-6 for n, v in expected.items())):
                raise RuntimeError("原方程式或尺寸回读异常")
        except Exception as undo:
            raise RuntimeError(f"联动失败且无法确认回退，未保存，请检查副本。{undo}") from exc
        raise RuntimeError(f"联动失败，已核对原方程式及尺寸，未保存。{exc}") from exc
