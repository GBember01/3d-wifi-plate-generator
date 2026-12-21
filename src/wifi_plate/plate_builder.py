"""Parametric build123d CAD generator & exporter for Wi-Fi QR + embedded NFC plaques."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import Iterable

import lib3mf
import segno
from build123d import (
    Align,
    Axis,
    Color,
    Compound,
    Edge,
    Face,
    Location,
    Locations,
    Part,
    Plane,
    RectangleRounded,
    SlotOverall,
    Solid,
    Text,
    Vector,
    Wire,
    chamfer,
    export_step,
    export_stl,
    extrude,
    make_face,
)
from build123d.build_enums import Mode
from build123d.build_part import BuildPart
from build123d.build_sketch import BuildSketch
from build123d.objects_part import Cylinder

from .i18n import Language, get_plate_strings
from .qr_geometry import build_manifold_qr_faces, verify_qr_solids
from .wifi_spec import (
    NFCTagSpec,
    ValidationReport,
    WifiConfig,
    WifiValidationError,
    validate_wifi_config,
)

LABEL_FONT_FAMILIES = [
    "DejaVu Sans",
    "Liberation Sans",
    "Noto Sans",
    "FreeSans",
    "Arial",
    "Helvetica",
]
LABEL_FONT_FILENAMES = [
    "DejaVuSans-Bold.ttf",
    "LiberationSans-Bold.ttf",
    "NotoSans-Bold.ttf",
    "FreeSansBold.ttf",
    "arialbd.ttf",
]

MONO_FONT_FAMILIES = [
    "JetBrainsMonoNL Nerd Font Mono",
    "JetBrains Mono NL",
    "JetBrains Mono",
    "DejaVu Sans Mono",
    "Liberation Mono",
    "Noto Sans Mono",
    "FreeMono",
    "Consolas",
    "Menlo",
]
MONO_FONT_FILENAMES = [
    "JetBrainsMonoNLNerdFontMono-Bold.ttf",
    "JetBrainsMonoNL-Bold.ttf",
    "JetBrainsMono-Bold.ttf",
    "DejaVuSansMono-Bold.ttf",
    "LiberationMono-Bold.ttf",
    "NotoSansMono-Bold.ttf",
    "FreeMonoBold.ttf",
    "consolab.ttf",
]


@dataclass(frozen=True)
class PlateConfig:
    """Physical plate, tolerance, and Bambu Lab A1 slicing parameters (all mm)."""

    plate_width_mm: float = 84.0
    min_plate_height_mm: float = 120.0
    corner_radius_mm: float = 5.0
    bottom_chamfer_mm: float = 0.40
    top_chamfer_mm: float = 0.40

    frame_inset_mm: float = 2.40
    frame_width_mm: float = 1.20
    divider_width_mm: float = 64.0
    divider_height_mm: float = 1.00

    layer_height_mm: float = 0.20
    bottom_wall_layers: int = 4  # 0.80 mm
    top_wall_layers: int = 5  # 1.00 mm (1 bridge + 4 solid top layers)
    graphic_layers: int = 3  # 0.60 mm raised dark relief

    embed_cavity: bool = True
    tag_diameter_clearance_mm: float = 1.10  # +0.55 mm radial for A1 hole shrinkage + variance
    tag_z_safety_margin_mm: float = 0.20  # min nozzle clearance above tag + IC die bump

    target_qr_size_mm: float = 59.40
    min_qr_module_mm: float = 1.20
    qr_edge_inset_mm: float = 0.04
    max_qr_version: int | None = None

    label_font_size_mm: float = 4.2
    nfc_hint_font_size_mm: float = 3.6
    value_max_font_mm: float = 5.8
    value_min_font_mm: float = 4.4  # keeps strokes >= ~0.55 mm for 0.4 mm nozzle
    language: Language = Language.EN
    label_font_path: str | None = None
    mono_font_path: str | None = None

    @property
    def inner_canvas_width_mm(self) -> float:
        return self.plate_width_mm - 2.0 * (self.frame_inset_mm + self.frame_width_mm)

    def cavity_layers_for(self, tag: NFCTagSpec) -> int:
        if not self.embed_cavity:
            return 0
        min_height = tag.nominal_thickness_mm + self.tag_z_safety_margin_mm
        return max(3, math.ceil(min_height / self.layer_height_mm - 1e-9))

    def z_stack(self, tag: NFCTagSpec) -> dict[str, float | int]:
        lh = self.layer_height_mm
        bottom_mm = round(self.bottom_wall_layers * lh, 4)
        cav_layers = self.cavity_layers_for(tag)
        cavity_mm = round(cav_layers * lh, 4)
        top_mm = round(self.top_wall_layers * lh, 4)
        base_mm = round(bottom_mm + cavity_mm + top_mm, 4)
        graphic_mm = round(self.graphic_layers * lh, 4)
        total_mm = round(base_mm + graphic_mm, 4)
        pause_cavity_layer = (
            self.bottom_wall_layers + cav_layers + 1 if self.embed_cavity else None
        )
        color_swap_layer = self.bottom_wall_layers + cav_layers + self.top_wall_layers + 1
        return {
            "bottom_mm": bottom_mm,
            "cavity_mm": cavity_mm,
            "top_mm": top_mm,
            "base_mm": base_mm,
            "graphic_mm": graphic_mm,
            "total_mm": total_mm,
            "pause_cavity_layer": pause_cavity_layer,
            "color_swap_layer": color_swap_layer,
        }


@dataclass(frozen=True)
class BuildResult:
    report: ValidationReport
    plate_width_mm: float
    plate_height_mm: float
    total_thickness_mm: float
    base_thickness_mm: float
    cavity_diameter_mm: float
    cavity_height_mm: float
    cavity_center_y_mm: float
    pause_cavity_layer: int | None
    color_swap_layer: int
    ssid_lines: list[str]
    ssid_font_mm: float
    password_lines: list[str]
    password_font_mm: float
    stl_path: Path
    threemf_path: Path
    step_path: Path | None
    base_stl_path: Path
    graphics_stl_path: Path


def _system_font_dirs() -> list[Path]:
    """Return standard per-OS user and system font directories that exist."""
    home = Path.home()
    candidates: list[Path] = []
    if sys.platform == "win32":
        windir = Path(os.environ.get("WINDIR", "C:/Windows"))
        local_app = os.environ.get("LOCALAPPDATA")
        candidates.append(windir / "Fonts")
        if local_app:
            candidates.append(Path(local_app) / "Microsoft/Windows/Fonts")
    elif sys.platform == "darwin":
        candidates.extend(
            [
                home / "Library/Fonts",
                Path("/Library/Fonts"),
                Path("/System/Library/Fonts"),
            ]
        )
    else:
        xdg_data = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share"))
        candidates.extend(
            [
                xdg_data / "fonts",
                home / ".fonts",
                Path("/usr/local/share/fonts"),
                Path("/usr/share/fonts"),
            ]
        )
    return [d for d in candidates if d.is_dir()]


def _fc_match_font(family: str, require_exact_family: bool = True) -> str | None:
    """Resolve a bold font file via fontconfig (`fc-match`), if installed."""
    if not shutil.which("fc-match"):
        return None
    proc = subprocess.run(
        ["fc-match", "-f", "%{family}|%{file}", f"{family}:style=Bold"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or "|" not in proc.stdout:
        return None
    matched_family, matched_file = proc.stdout.strip().split("|", 1)
    if not matched_file or not Path(matched_file).is_file():
        return None
    if require_exact_family:
        matched_names = {n.strip().lower() for n in matched_family.split(",")}
        if family.lower() not in matched_names:
            return None
    return matched_file


def resolve_font(
    families: Iterable[str],
    filenames: Iterable[str],
    generic_family: str,
    explicit_path: str | None = None,
) -> str:
    """Resolve a bold TTF/OTF font portably across Linux, macOS, and Windows."""
    if explicit_path:
        p = Path(explicit_path).expanduser()
        if p.is_file():
            return str(p)
        raise FileNotFoundError(f"Specified font file does not exist: {explicit_path}")

    # 1. Query fontconfig (fast, respects user & distro font paths)
    for fam in families:
        found = _fc_match_font(fam, require_exact_family=True)
        if found:
            return found

    # 2. Search standard OS font directories by filename (macOS / Windows / minimal Linux)
    wanted = {name.lower(): idx for idx, name in enumerate(filenames)}
    best_match: tuple[int, str] | None = None
    for font_dir in _system_font_dirs():
        for root, _, files in os.walk(font_dir):
            for fname in files:
                rank = wanted.get(fname.lower())
                if rank is not None and (best_match is None or rank < best_match[0]):
                    best_match = (rank, str(Path(root) / fname))
                    if rank == 0:
                        return best_match[1]
    if best_match is not None:
        return best_match[1]

    # 3. Last-resort fontconfig generic fallback (sans-serif / monospace)
    generic = _fc_match_font(generic_family, require_exact_family=False)
    if generic:
        return generic

    raise FileNotFoundError(
        f"Could not find a suitable bold {generic_family} font on this system. "
        "Install DejaVu/Liberation/JetBrains Mono fonts or pass --label-font / --mono-font."
    )


def _split_evenly(text: str, num_lines: int) -> list[str]:
    """Split a credential string into `num_lines` balanced chunks without losing chars."""
    if num_lines <= 1:
        return [text]
    n = len(text)
    base, rem = divmod(n, num_lines)
    lines: list[str] = []
    idx = 0
    for i in range(num_lines):
        step = base + (1 if i < rem else 0)
        lines.append(text[idx : idx + step])
        idx += step
    return lines


def _fit_text_block(
    text: str,
    font_path: str,
    max_width_mm: float,
    max_font_mm: float,
    min_font_mm: float,
    max_lines: int,
    field_name: str,
) -> tuple[list[str], float, list[Compound]]:
    """Find the largest readable font size & minimal line wrapping that fits max_width_mm."""
    for num_lines in range(1, max_lines + 1):
        lines = _split_evenly(text, num_lines)
        # Measure at reference size 10.0 mm to compute exact scale factor
        widths_at_10: list[float] = []
        for line in lines:
            sample = Text(line, font_size=10.0, font_path=font_path)
            if len(sample.faces()) == 0:
                raise WifiValidationError(
                    f"{field_name} contains characters that could not be rendered by font {font_path}."
                )
            widths_at_10.append(sample.bounding_box().size.X)

        max_w10 = max(widths_at_10)
        fit_size = min(max_font_mm, (max_width_mm / max_w10) * 10.0)
        # Round down to 0.1 mm increments
        fit_size = math.floor(fit_size * 10.0) / 10.0
        if fit_size >= min_font_mm:
            rendered = [
                Text(
                    line,
                    font_size=fit_size,
                    font_path=font_path,
                    align=(Align.CENTER, Align.CENTER),
                )
                for line in lines
            ]
            # Verify final rendered widths against max_width_mm
            if all(r.bounding_box().size.X <= max_width_mm + 0.05 for r in rendered):
                return lines, fit_size, rendered

    raise WifiValidationError(
        f"{field_name} ('{text}') cannot fit printably within {max_width_mm:.1f} mm "
        f"using up to {max_lines} lines at >= {min_font_mm:.1f} mm font size."
    )


def _read_binary_stl(
    stl_path: Path,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    data = stl_path.read_bytes()
    tri_count = struct.unpack_from("<I", data, 80)[0]
    vert_map: dict[tuple[float, float, float], int] = {}
    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    offset = 84
    for _ in range(tri_count):
        vals = struct.unpack_from("<12fH", data, offset)
        offset += 50
        tri_idx = []
        for k in range(3):
            v = (vals[3 + 3 * k], vals[4 + 3 * k], vals[5 + 3 * k])
            idx = vert_map.get(v)
            if idx is None:
                idx = len(vertices)
                vert_map[v] = idx
                vertices.append(v)
            tri_idx.append(idx)
        triangles.append((tri_idx[0], tri_idx[1], tri_idx[2]))
    return vertices, triangles


def export_two_body_3mf(
    base_stl_path: Path, graphics_stl_path: Path, out_3mf_path: Path
) -> None:
    """Export a clean 2-body 3MF (plate_base + qr_and_text) for OrcaSlicer / Bambu Studio."""
    wrapper = lib3mf.get_wrapper()
    model = wrapper.CreateModel()
    model.SetUnit(lib3mf.ModelUnit.MilliMeter)

    base_materials = model.AddBaseMaterialGroup()
    white_mat = base_materials.AddMaterial(
        "White PLA", wrapper.RGBAToColor(242, 242, 240, 255)
    )
    black_mat = base_materials.AddMaterial(
        "Black PLA", wrapper.RGBAToColor(26, 26, 30, 255)
    )

    def add_stl_body(stl_path: Path, name: str, mat_id: int) -> None:
        verts, tris = _read_binary_stl(stl_path)
        mesh_obj = model.AddMeshObject()
        mesh_obj.SetName(name)
        mesh_obj.SetObjectLevelProperty(base_materials.GetResourceID(), mat_id)
        for x, y, z in verts:
            pos = lib3mf.Position()
            pos.Coordinates[0] = x
            pos.Coordinates[1] = y
            pos.Coordinates[2] = z
            mesh_obj.AddVertex(pos)
        for i0, i1, i2 in tris:
            tri = lib3mf.Triangle()
            tri.Indices[0] = i0
            tri.Indices[1] = i1
            tri.Indices[2] = i2
            mesh_obj.AddTriangle(tri)
        model.AddBuildItem(mesh_obj, wrapper.GetIdentityTransform())

    add_stl_body(base_stl_path, "plate_base", white_mat)
    add_stl_body(graphics_stl_path, "qr_and_text", black_mat)

    writer = model.QueryWriter("3mf")
    writer.WriteToFile(str(out_3mf_path))


def _build_wave_wing_faces(z_height: float, side: int = 1) -> Compound:
    """Build a crisp contactless/NFC wave wing (2 concentric outward arcs).

    `side=+1` faces right `))`, `side=-1` faces left `((`.
    Stroke width is 0.68 mm with 0.54 mm gap for reliable 0.4 mm nozzle extrusion.
    Centered vertically at Y = 0, with inner bounding edge at X = 0 (for side=+1)
    or outer/inner edge mirrored cleanly (for side=-1).
    """
    stroke = 0.68
    half_w = stroke / 2.0
    arc_radii = (1.85, 3.07)  # gap = 3.07 - 0.34 - (1.85 + 0.34) = 0.54 mm
    half_angle_rad = math.radians(40.0)

    def arc_ring_face(r_mid: float) -> Face:
        r_out = r_mid + half_w
        r_in = r_mid - half_w
        p_out_bot = Vector(side * r_out * math.cos(-half_angle_rad), r_out * math.sin(-half_angle_rad), z_height)
        p_out_mid = Vector(side * r_out, 0.0, z_height)
        p_out_top = Vector(side * r_out * math.cos(half_angle_rad), r_out * math.sin(half_angle_rad), z_height)
        p_in_top = Vector(side * r_in * math.cos(half_angle_rad), r_in * math.sin(half_angle_rad), z_height)
        p_in_mid = Vector(side * r_in, 0.0, z_height)
        p_in_bot = Vector(side * r_in * math.cos(-half_angle_rad), r_in * math.sin(-half_angle_rad), z_height)

        c_top = Vector(side * r_mid * math.cos(half_angle_rad), r_mid * math.sin(half_angle_rad), z_height)
        c_bot = Vector(side * r_mid * math.cos(-half_angle_rad), r_mid * math.sin(-half_angle_rad), z_height)
        cap_top_mid = c_top + Vector(-side * math.sin(half_angle_rad) * half_w, math.cos(half_angle_rad) * half_w, 0.0)
        cap_bot_mid = c_bot + Vector(-side * math.sin(half_angle_rad) * half_w, -math.cos(half_angle_rad) * half_w, 0.0)

        edges = [
            Edge.make_three_point_arc(p_out_bot, p_out_mid, p_out_top),
            Edge.make_three_point_arc(p_out_top, cap_top_mid, p_in_top),
            Edge.make_three_point_arc(p_in_top, p_in_mid, p_in_bot),
            Edge.make_three_point_arc(p_in_bot, cap_bot_mid, p_out_bot),
        ]
        return make_face(Wire(edges))

    wing = Compound(children=[arc_ring_face(r) for r in arc_radii])
    bb = wing.bounding_box()
    # Center wing at (0, 0) in XY so left/right placement is perfectly symmetric
    return wing.move(Location((-(bb.min.X + bb.max.X) / 2.0, -(bb.min.Y + bb.max.Y) / 2.0, 0.0)))


def build_plate(
    wifi: WifiConfig,
    tag: NFCTagSpec,
    plate: PlateConfig,
    out_dir: Path,
    basename: str = "wifi_qr_plate",
    export_step_file: bool = True,
    require_dual_ndef: bool = False,
) -> BuildResult:
    """Validate, build, verify, and export the Wi-Fi QR + NFC plaque."""
    report = validate_wifi_config(
        config=wifi,
        tag=tag if plate.embed_cavity else None,
        inner_canvas_width_mm=plate.inner_canvas_width_mm,
        target_qr_size_mm=plate.target_qr_size_mm,
        min_module_mm=plate.min_qr_module_mm,
        max_qr_version=plate.max_qr_version,
        require_dual_ndef=require_dual_ndef,
    )

    label_font = resolve_font(
        LABEL_FONT_FAMILIES,
        LABEL_FONT_FILENAMES,
        generic_family="sans-serif",
        explicit_path=plate.label_font_path,
    )
    mono_font = resolve_font(
        MONO_FONT_FAMILIES,
        MONO_FONT_FILENAMES,
        generic_family="monospace",
        explicit_path=plate.mono_font_path,
    )
    z = plate.z_stack(tag)
    z0 = float(z["base_mm"])
    graphic_h = float(z["graphic_mm"])

    # Fit SSID & optional Password text cleanly inside the inner frame
    text_max_w = plate.inner_canvas_width_mm - 6.0  # >= 3 mm margin on each side
    ssid_lines, ssid_font_mm, ssid_shapes = _fit_text_block(
        text=wifi.ssid,
        font_path=mono_font,
        max_width_mm=text_max_w,
        max_font_mm=plate.value_max_font_mm,
        min_font_mm=plate.value_min_font_mm,
        max_lines=2,
        field_name="SSID",
    )

    password_lines: list[str] = []
    password_font_mm = 0.0
    password_shapes: list[Compound] = []
    if wifi.security.requires_password and wifi.password:
        password_lines, password_font_mm, password_shapes = _fit_text_block(
            text=wifi.password,
            font_path=mono_font,
            max_width_mm=text_max_w,
            max_font_mm=min(5.6, plate.value_max_font_mm),
            min_font_mm=plate.value_min_font_mm,
            max_lines=3,
            field_name="Password",
        )

    # Render localized labels ("WI-FI" centered; optional "PASSWORD" / "SENHA" centered)
    strings = get_plate_strings(plate.language)
    wifi_label = Text(
        strings.wifi_header,
        font_size=plate.label_font_size_mm,
        font_path=label_font,
        align=(Align.CENTER, Align.CENTER),
    )
    pw_label = (
        Text(
            strings.password_label,
            font_size=plate.label_font_size_mm * 0.90,
            font_path=label_font,
            align=(Align.CENTER, Align.CENTER),
        )
        if password_shapes
        else None
    )

    # Optional symmetrical NFC contactless badge embedded in the divider bar when cavity is enabled
    nfc_left_wing: Compound | None = None
    nfc_right_wing: Compound | None = None
    nfc_text: Compound | None = None
    divider_top_half_h = plate.divider_height_mm / 2.0
    divider_visual_bot_half_h = plate.divider_height_mm / 2.0
    if plate.embed_cavity:
        nfc_left_wing = _build_wave_wing_faces(z0, side=-1)
        nfc_right_wing = _build_wave_wing_faces(z0, side=+1)
        nfc_text = Text(
            strings.nfc_hint,
            font_size=plate.nfc_hint_font_size_mm,
            font_path=label_font,
            align=(Align.CENTER, Align.CENTER),
        )
        # Keep full quiet zone above the tallest tip of the wave arcs,
        # while centering the lower text panel against the visual text/bar baseline.
        divider_top_half_h = max(
            plate.divider_height_mm / 2.0,
            nfc_right_wing.bounding_box().size.Y / 2.0,
            nfc_text.bounding_box().size.Y / 2.0,
        )
        divider_visual_bot_half_h = max(
            plate.divider_height_mm / 2.0,
            nfc_text.bounding_box().size.Y / 2.0,
        )

    # Vertical layout from top down inside the inner frame
    frame_margin = plate.frame_inset_mm + plate.frame_width_mm
    quiet_y = max(7.80, 4.2 * report.qr_module_size_mm)
    qr_section_h = quiet_y + report.qr_size_mm + quiet_y

    # Measure required height of the credentials panel below the divider
    def _line_step(font_mm: float) -> float:
        return font_mm * 1.28

    text_items: list[tuple[Compound, float]] = []  # (shape, offset below top of text block)
    cursor = 0.0

    wifi_h = wifi_label.bounding_box().size.Y
    text_items.append((wifi_label, cursor + wifi_h / 2.0))
    cursor += wifi_h + 3.2

    ssid_step = _line_step(ssid_font_mm)
    for i, shp in enumerate(ssid_shapes):
        h = shp.bounding_box().size.Y
        text_items.append((shp, cursor + h / 2.0))
        cursor += ssid_step if i < len(ssid_shapes) - 1 else h

    if pw_label is not None and password_shapes:
        cursor += 4.6
        pw_lh = pw_label.bounding_box().size.Y
        text_items.append((pw_label, cursor + pw_lh / 2.0))
        cursor += pw_lh + 3.2

        pw_step = _line_step(password_font_mm)
        for i, shp in enumerate(password_shapes):
            h = shp.bounding_box().size.Y
            text_items.append((shp, cursor + h / 2.0))
            cursor += pw_step if i < len(password_shapes) - 1 else h

    text_block_h = cursor
    min_text_padding = 4.6
    required_lower_h = text_block_h + 2.0 * min_text_padding
    divider_total_h = divider_top_half_h + divider_visual_bot_half_h
    required_plate_h = 2.0 * frame_margin + qr_section_h + divider_total_h + required_lower_h
    plate_height_mm = max(plate.min_plate_height_mm, math.ceil(required_plate_h / 2.0) * 2.0)

    # Compute exact Y coordinates (plate centered at Y = 0)
    inner_top_y = plate_height_mm / 2.0 - frame_margin
    inner_bot_y = -inner_top_y

    qr_top_y = inner_top_y - quiet_y
    qr_center_y = qr_top_y - report.qr_size_mm / 2.0
    qr_bottom_y = qr_top_y - report.qr_size_mm
    divider_y = qr_bottom_y - quiet_y - divider_top_half_h

    # Optically center the text block between the visual bottom of the divider/NFC text
    # and the inner bottom frame (slight +0.4 mm lift compensates for all-caps top vs descenders).
    lower_top_y = divider_y - divider_visual_bot_half_h
    lower_center_y = (lower_top_y + inner_bot_y) / 2.0 + 0.4
    text_block_top_y = lower_center_y + text_block_h / 2.0

    cavity_dia = tag.diameter_mm + plate.tag_diameter_clearance_mm
    cavity_h = float(z["cavity_mm"])
    bottom_mm = float(z["bottom_mm"])

    # 1. Build base plate (+ optional embedded NFC cavity)
    with BuildPart() as bp:
        with BuildSketch(Plane.XY):
            RectangleRounded(
                plate.plate_width_mm,
                plate_height_mm,
                plate.corner_radius_mm,
                align=(Align.CENTER, Align.CENTER),
            )
        extrude(amount=z0)

        bottom_edges = bp.edges().filter_by_position(Axis.Z, -0.01, 0.01)
        chamfer(bottom_edges, length=plate.bottom_chamfer_mm)
        top_edges = bp.edges().filter_by_position(Axis.Z, z0 - 0.01, z0 + 0.01)
        chamfer(top_edges, length=plate.top_chamfer_mm)

        if plate.embed_cavity:
            with BuildPart(
                Location((0.0, qr_center_y, bottom_mm)), mode=Mode.SUBTRACT
            ):
                Cylinder(
                    radius=cavity_dia / 2.0,
                    height=cavity_h,
                    align=(Align.CENTER, Align.CENTER, Align.MIN),
                )

    base = bp.part
    base.label = "plate_base"
    base.color = Color(0.95, 0.95, 0.94)

    # 2. Build raised dark graphics (frame, divider, QR, centered text)
    solids: list[Solid] = []

    outer_w = plate.plate_width_mm - 2.0 * plate.frame_inset_mm
    outer_h = plate_height_mm - 2.0 * plate.frame_inset_mm
    outer_r = max(1.0, plate.corner_radius_mm - plate.frame_inset_mm)
    inner_w = outer_w - 2.0 * plate.frame_width_mm
    inner_h = outer_h - 2.0 * plate.frame_width_mm
    inner_r = max(0.6, outer_r - plate.frame_width_mm)

    with BuildSketch(Plane.XY.offset(z0)) as frame_sk:
        RectangleRounded(outer_w, outer_h, outer_r)
        RectangleRounded(inner_w, inner_h, inner_r, mode=Mode.SUBTRACT)
    solids.extend(extrude(frame_sk.sketch, amount=graphic_h).solids())

    if (
        plate.embed_cavity
        and nfc_left_wing is not None
        and nfc_right_wing is not None
        and nfc_text is not None
    ):
        # Split divider with centered NFC text flanked symmetrically by (( and )) wave wings
        wing_w = nfc_right_wing.bounding_box().size.X
        text_w = nfc_text.bounding_box().size.X
        wing_gap = 2.0
        wing_cx = text_w / 2.0 + wing_gap + wing_w / 2.0
        badge_half_w = text_w / 2.0 + wing_gap + wing_w

        moved_hint = nfc_text.move(Location((0.0, divider_y, z0)))
        moved_left = nfc_left_wing.move(Location((-wing_cx, divider_y, 0.0)))
        moved_right = nfc_right_wing.move(Location((wing_cx, divider_y, 0.0)))
        solids.extend(extrude(moved_hint, amount=graphic_h).solids())
        solids.extend(extrude(moved_left, amount=graphic_h).solids())
        solids.extend(extrude(moved_right, amount=graphic_h).solids())

        badge_pad = 3.0
        half_div = plate.divider_width_mm / 2.0
        seg_w = half_div - (badge_half_w + badge_pad)
        if seg_w >= 4.0:
            seg_cx = badge_half_w + badge_pad + seg_w / 2.0
            with BuildSketch(Plane.XY.offset(z0)) as div_sk:
                with Locations([(-seg_cx, divider_y), (seg_cx, divider_y)]):
                    SlotOverall(seg_w, plate.divider_height_mm)
            solids.extend(extrude(div_sk.sketch, amount=graphic_h).solids())
    else:
        with BuildSketch(Plane.XY.offset(z0)) as div_sk:
            with Locations([(0.0, divider_y)]):
                SlotOverall(plate.divider_width_mm, plate.divider_height_mm)
        solids.extend(extrude(div_sk.sketch, amount=graphic_h).solids())

    qr = segno.make(report.qr_payload, error=wifi.error_correction.upper())
    matrix = [[bool(c) for c in row] for row in qr.matrix]
    qr_faces = build_manifold_qr_faces(
        matrix=matrix,
        module_size=report.qr_module_size_mm,
        inset=plate.qr_edge_inset_mm,
        center_x=0.0,
        center_y=qr_center_y,
        z_height=z0,
    )
    for face in qr_faces:
        solids.extend(extrude(face, amount=graphic_h).solids())

    for shp, offset_from_top in text_items:
        y_pos = text_block_top_y - offset_from_top
        moved = shp.move(Location((0.0, y_pos, z0)))
        solids.extend(extrude(moved, amount=graphic_h).solids())

    graphics = Compound(children=solids, label="qr_and_text")
    graphics.color = Color(0.10, 0.10, 0.12)

    # 3. Fuse for watertight single-body STL & STEP
    combined = base.fuse(*graphics.solids())
    if isinstance(combined, Compound):
        fused_solids = combined.solids()
        assert len(fused_solids) == 1, f"Expected 1 fused solid, got {len(fused_solids)}"
        combined = fused_solids[0]
    combined.label = basename

    # 4. Automated verification
    assert base.is_valid, "Base plate solid is invalid"
    assert graphics.is_valid, "Graphics compound is invalid"
    assert combined.is_valid, "Combined solid is invalid"
    bb = combined.bounding_box()
    assert abs(bb.size.X - plate.plate_width_mm) < 1e-3
    assert abs(bb.size.Y - plate_height_mm) < 1e-3
    assert abs(bb.size.Z - float(z["total_mm"])) < 1e-3

    if plate.embed_cavity:
        z_cav_mid = bottom_mm + cavity_h / 2.0
        assert base.is_inside(Vector(0.0, qr_center_y, bottom_mm / 2.0))
        assert not base.is_inside(Vector(0.0, qr_center_y, z_cav_mid))
        assert not base.is_inside(Vector(tag.diameter_mm / 2.0, qr_center_y, z_cav_mid))
        assert base.is_inside(Vector(cavity_dia / 2.0 + 1.0, qr_center_y, z_cav_mid))
        assert base.is_inside(Vector(0.0, qr_center_y, z0 - float(z["top_mm"]) / 2.0))

    verify_qr_solids(
        graphics=graphics,
        matrix=matrix,
        module_size=report.qr_module_size_mm,
        qr_center_y=qr_center_y,
        z_probe=z0 + graphic_h / 2.0,
    )

    # 5. Export artifacts
    out_dir.mkdir(parents=True, exist_ok=True)
    stl_path = out_dir / f"{basename}.stl"
    base_stl_path = out_dir / f"{basename}_base.stl"
    gfx_stl_path = out_dir / f"{basename}_graphics.stl"
    threemf_path = out_dir / f"{basename}.3mf"
    step_path = out_dir / f"{basename}.step" if export_step_file else None

    export_stl(combined, stl_path, tolerance=0.01, angular_tolerance=0.1)
    export_stl(base, base_stl_path, tolerance=0.01, angular_tolerance=0.1)
    export_stl(graphics, gfx_stl_path, tolerance=0.01, angular_tolerance=0.1)
    export_two_body_3mf(base_stl_path, gfx_stl_path, threemf_path)
    if step_path is not None:
        export_step(combined, step_path)

    return BuildResult(
        report=report,
        plate_width_mm=plate.plate_width_mm,
        plate_height_mm=plate_height_mm,
        total_thickness_mm=float(z["total_mm"]),
        base_thickness_mm=z0,
        cavity_diameter_mm=cavity_dia if plate.embed_cavity else 0.0,
        cavity_height_mm=cavity_h if plate.embed_cavity else 0.0,
        cavity_center_y_mm=qr_center_y,
        pause_cavity_layer=z["pause_cavity_layer"],  # type: ignore[arg-type]
        color_swap_layer=int(z["color_swap_layer"]),
        ssid_lines=ssid_lines,
        ssid_font_mm=ssid_font_mm,
        password_lines=password_lines,
        password_font_mm=password_font_mm,
        stl_path=stl_path,
        threemf_path=threemf_path,
        step_path=step_path,
        base_stl_path=base_stl_path,
        graphics_stl_path=gfx_stl_path,
    )


def render_previews(result: BuildResult, out_dir: Path, basename: str) -> list[Path]:
    """Render top-down and isometric PNG previews with OpenSCAD if installed."""
    if not shutil.which("openscad"):
        return []

    out_dir.mkdir(parents=True, exist_ok=True)
    top_png = out_dir / f"{basename}_top.png"
    iso_png = out_dir / f"{basename}_iso.png"

    scad_src = f"""
color([0.95, 0.95, 0.93]) import("{result.base_stl_path.resolve().as_posix()}", convexity=10);
color([0.10, 0.10, 0.12]) import("{result.graphics_stl_path.resolve().as_posix()}", convexity=10);
"""
    cam_dist = max(340.0, result.plate_height_mm * 2.85)
    with tempfile.NamedTemporaryFile("w", suffix=".scad", delete=False) as tf:
        tf.write(scad_src)
        scad_path = Path(tf.name)

    try:
        subprocess.run(
            [
                "openscad",
                "-o",
                str(top_png),
                "--imgsize=1000,1400",
                "--projection=o",
                f"--camera=0,0,0,0,0,0,{cam_dist:.0f}",
                "--colorscheme=Tomorrow",
                str(scad_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                "openscad",
                "-o",
                str(iso_png),
                "--imgsize=1200,1000",
                "--projection=p",
                f"--camera=0,-5,0,50,0,28,{cam_dist * 0.80:.0f}",
                "--colorscheme=Tomorrow",
                str(scad_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        scad_path.unlink(missing_ok=True)

    return [top_png, iso_png]
