"""开放模型（IFC/STEP）最小管线（Phase 13，ADR-0051）。

可选能力：经 extras bim（ifcopenshell/trimesh）处理 IFC，经 cad（OCP/OCCT）处理 STEP。
核心默认依赖不含本包的第三方后端；缺后端时显式 backend_missing / not_implemented，
二维主线不受影响。全部公开入口见 docs/model-ifc.md。
"""

from __future__ import annotations

from ._common import ModelError, bim_backend_available, cad_backend_available
from .consistency import check_consistency, check_consistency_in_project
from .coordination import (
    check_model_alignment,
    check_net_height,
    compare_ifc_versions,
    compute_quantities,
    coordination_backend_available,
    export_clashes_bcf,
    load_boq_mapping,
    map_4d_activities,
    merge_ifc_models,
    render_coordination_svg,
    run_clash_detection,
)
from .ifc_elements import extract_ifc_elements, extract_ifc_elements_in_project
from .ifc_geometry import extract_ifc_geometry, extract_ifc_geometry_in_project
from .ifc_source import register_ifc_source, register_ifc_source_in_project
from .ifc_view import render_ifc_view, render_ifc_view_in_project, verify_output_sha256
from .step_model import read_step_model, register_step_source, register_step_source_in_project
from .synthetic import build_synthetic_ifc, build_synthetic_step

__all__ = [
    "ModelError",
    "bim_backend_available",
    "cad_backend_available",
    "register_ifc_source",
    "register_ifc_source_in_project",
    "extract_ifc_elements",
    "extract_ifc_elements_in_project",
    "extract_ifc_geometry",
    "extract_ifc_geometry_in_project",
    "render_ifc_view",
    "render_ifc_view_in_project",
    "verify_output_sha256",
    "check_consistency",
    "check_consistency_in_project",
    "check_model_alignment",
    "merge_ifc_models",
    "run_clash_detection",
    "export_clashes_bcf",
    "check_net_height",
    "load_boq_mapping",
    "compute_quantities",
    "compare_ifc_versions",
    "map_4d_activities",
    "render_coordination_svg",
    "coordination_backend_available",
    "register_step_source",
    "register_step_source_in_project",
    "read_step_model",
    "build_synthetic_ifc",
    "build_synthetic_step",
    "NOT_IMPLEMENTED",
]

NOT_IMPLEMENTED = [
    "ifc_zip_package",
    "ifc_brep_editing_and_metric_validation",
    "georeferencing_reprojection",
    "custom_section_height_m",
    "dimension_annotations_in_svg",
    # Phase 14（ADR-0053）已实现碰撞/净高/量算/差异/4D/三投影 SVG，见 coordination；
    # 原 "collision_clearance_and_net_height_phase14" 条目已由其 NOT_IMPLEMENTED 接替。
    "step_product_structure_and_names_xcaf",
    "doctor_optional_modules_registration_for_bim_cad",
]
