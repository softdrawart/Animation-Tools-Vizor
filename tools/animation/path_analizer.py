import bpy
import math
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import Operator, Panel, PropertyGroup, UIList


# -------------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------------

def _set_pose_bone_select(pb, state: bool):
    """Blender 5.0+ uses PoseBone.select; fallback to Bone.select for older versions."""
    if hasattr(pb, "select"):
        pb.select = state
    else:
        pb.bone.select = state


def _dominant_axis(vec) -> str:
    axes = ("X", "Y", "Z")
    idx = max(range(3), key=lambda i: abs(vec[i]))
    sign = "+" if vec[idx] >= 0 else "-"
    return f"{sign}{axes[idx]}"


def _frame_animation_editors(context, f_start: int, f_end: int):
    """Frame [f_start, f_end] horizontally in all open animation editors."""
    wm = context.window_manager
    if wm is None:
        return

    for window in wm.windows:
        screen = window.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type not in {'GRAPH_EDITOR', 'DOPESHEET_EDITOR', 'NLA_EDITOR'}:
                continue
            region = next((r for r in area.regions if r.type == 'WINDOW'), None)
            if region is None or region.width <= 1 or region.height <= 1:
                continue

            try:
                with context.temp_override(window=window, area=area, region=region):
                    # 1. Reset view so the target range is within the visible canvas
                    if area.type == 'GRAPH_EDITOR':
                        bpy.ops.graph.view_all(include_handles=False)
                    elif area.type == 'DOPESHEET_EDITOR':
                        bpy.ops.action.view_all()
                    elif area.type == 'NLA_EDITOR':
                        bpy.ops.nla.view_all()

                    # 2. Zoom horizontally to the exact preview range
                    x1 = region.view2d.view_to_region(float(f_start), 0.0, clip=False)[0]
                    x2 = region.view2d.view_to_region(float(f_end), 0.0, clip=False)[0]

                    xmin = max(0, min(region.width - 1, int(round(min(x1, x2)))))
                    xmax = max(0, min(region.width - 1, int(round(max(x1, x2)))))

                    if xmax - xmin >= 4:
                        bpy.ops.view2d.zoom_border(
                            xmin=xmin,
                            xmax=xmax,
                            ymin=0,
                            ymax=region.height - 1,
                            wait_for_input=False,
                            zoom_out=False,
                        )
            except Exception:
                pass

            area.tag_redraw()


def _focus_issue(context, item):
    """Set preview range, jump to peak frame, select/activate the pose bone, and frame editors."""
    scene = context.scene
    props = scene.path_analyzer

    # 1. Set preview range and jump playhead
    pad = props.preview_padding
    p_start = max(scene.frame_start, item.frame_start - pad)
    p_end = min(scene.frame_end, item.frame_end + pad)

    scene.use_preview_range = True
    scene.frame_preview_start = p_start
    scene.frame_preview_end = p_end
    scene.frame_current = item.peak_frame

    # 2. Select and activate the target pose bone
    arm = bpy.data.objects.get(item.armature_name) if item.armature_name else context.active_object
    if arm is not None and arm.type == 'ARMATURE':
        if context.view_layer.objects.active != arm:
            context.view_layer.objects.active = arm

        if arm.mode != 'POSE':
            try:
                bpy.ops.object.mode_set(mode='POSE')
            except RuntimeError:
                arm = None

        if arm is not None:
            target_pb = arm.pose.bones.get(item.bone_name)
            if target_pb is not None:
                for pb in arm.pose.bones:
                    _set_pose_bone_select(pb, False)
                _set_pose_bone_select(target_pb, True)
                arm.data.bones.active = target_pb.bone

    # 3. Frame the preview range in Graph Editor, Dope Sheet, Timeline, and NLA
    if props.auto_frame_editors:
        _frame_animation_editors(context, p_start, p_end)


def _on_active_index_update(self, context):
    if 0 <= self.active_index < len(self.items):
        _focus_issue(context, self.items[self.active_index])


def _draw_wrapped_lines(layout, text: str, width: int = 38, icon: str = 'NONE'):
    """Draw multi-line text cleanly inside a narrow sidebar panel."""
    for idx, paragraph in enumerate(text.split("\n")):
        words = paragraph.split()
        line = ""
        first_line = (idx == 0)
        for word in words:
            if len(line) + len(word) + 1 > width:
                layout.label(text=line, icon=icon if first_line else 'NONE')
                first_line = False
                line = word
            else:
                line = f"{line} {word}".strip()
        if line:
            layout.label(text=line, icon=icon if first_line else 'NONE')


# -------------------------------------------------------------------------
# Property Groups
# -------------------------------------------------------------------------

class PATHANALYZER_PG_item(PropertyGroup):
    armature_name: StringProperty(name="Armature")
    bone_name: StringProperty(name="Bone")
    frame_start: IntProperty(name="Start Frame")
    frame_end: IntProperty(name="End Frame")
    peak_frame: IntProperty(name="Peak Frame")
    frames_label: StringProperty(name="Frames")
    issue_title: StringProperty(name="Issue Type")
    metrics_text: StringProperty(name="Metrics")
    guidance_text: StringProperty(name="What to Look For")


class PATHANALYZER_PG_settings(PropertyGroup):
    items: CollectionProperty(type=PATHANALYZER_PG_item)
    active_index: IntProperty(
        name="Active Issue",
        default=-1,
        update=_on_active_index_update,
    )

    # Check toggles
    check_loc_jump: BoolProperty(
        name="Location Jumps",
        description="Check for single-frame position teleports or excessive speed",
        default=True,
    )
    check_loc_pop: BoolProperty(
        name="Location Pops",
        description="Check for abrupt position acceleration or sharp direction reversals",
        default=True,
    )
    check_rot_jump: BoolProperty(
        name="Rotation Jumps",
        description="Check for large single-frame rotation snaps or 180° flips",
        default=True,
    )
    check_rot_pop: BoolProperty(
        name="Rotation Pops",
        description="Check for abrupt rotational speed changes or sudden twist reversals",
        default=True,
    )

    # Thresholds
    loc_jump_threshold: FloatProperty(
        name="Max Loc Jump",
        description="Flag if bone moves further than this distance in 1 frame",
        default=0.25,
        min=0.001,
        soft_max=5.0,
        unit='LENGTH',
    )
    loc_pop_threshold: FloatProperty(
        name="Max Loc Pop",
        description="Flag abrupt velocity/direction changes (acceleration spike)",
        default=0.30,
        min=0.001,
        soft_max=5.0,
        unit='LENGTH',
    )
    rot_jump_threshold: FloatProperty(
        name="Max Rot Jump (°)",
        description="Flag if bone rotates more than this angle in 1 frame",
        default=35.0,
        min=0.1,
        max=180.0,
    )
    rot_pop_threshold: FloatProperty(
        name="Max Rot Pop (°)",
        description="Flag abrupt angular acceleration or rotational reversal between frames",
        default=40.0,
        min=0.1,
        max=180.0,
    )

    # General settings
    use_preview_range: BoolProperty(
        name="Use Preview Range",
        description="Analyze only the current preview range if enabled",
        default=False,
    )
    auto_frame_editors: BoolProperty(
        name="Frame Animation Editors",
        description="Automatically zoom Graph Editor, Dope Sheet, Timeline, and NLA to the preview range",
        default=True,
    )
    sample_point: EnumProperty(
        name="Track Point",
        description="Bone point used for location velocity/acceleration checks",
        items=[
            ('HEAD', "Head", "Track bone head (pivot) in world space"),
            ('TAIL', "Tail", "Track bone tail (tip) in world space"),
        ],
        default='HEAD',
    )
    merge_gap: IntProperty(
        name="Group Gap",
        description="Merge flagged frames within this many frames into a single list item",
        default=3,
        min=1,
        max=30,
    )
    preview_padding: IntProperty(
        name="Preview Padding",
        description="Extra frames added before and after the flagged range when clicking an item",
        default=5,
        min=0,
        max=50,
    )


# -------------------------------------------------------------------------
# Operators
# -------------------------------------------------------------------------

class PATHANALYZER_OT_analyze(Operator):
    """Analyze selected pose bones for enabled location/rotation spikes and pops"""
    bl_idname = "pose.path_analyzer_run"
    bl_label = "Analyze Selected Bones"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (
            obj is not None
            and obj.type == 'ARMATURE'
            and context.mode == 'POSE'
            and bool(context.selected_pose_bones)
        )

    def execute(self, context):
        scene = context.scene
        props = scene.path_analyzer

        if not (props.check_loc_jump or props.check_loc_pop or props.check_rot_jump or props.check_rot_pop):
            self.report({'WARNING'}, "Enable at least one check (Location or Rotation) first.")
            return {'CANCELLED'}

        arm = context.active_object
        selected_bones = list(context.selected_pose_bones)

        if props.use_preview_range and scene.use_preview_range:
            f_start = scene.frame_preview_start
            f_end = scene.frame_preview_end
        else:
            f_start = scene.frame_start
            f_end = scene.frame_end

        if f_end - f_start < 2:
            self.report({'WARNING'}, "Frame range must be at least 3 frames.")
            return {'CANCELLED'}

        orig_frame = scene.frame_current
        bone_names = [pb.name for pb in selected_bones]
        positions = {name: [] for name in bone_names}
        rotations = {name: [] for name in bone_names}

        # 1. Sample evaluated world-space transforms per frame
        try:
            for f in range(f_start, f_end + 1):
                scene.frame_set(f)
                mw = arm.matrix_world
                for name in bone_names:
                    pb = arm.pose.bones[name]
                    pos = (mw @ pb.tail).copy() if props.sample_point == 'TAIL' else (mw @ pb.head).copy()
                    rot = (mw @ pb.matrix).to_quaternion().normalized()
                    positions[name].append(pos)
                    rotations[name].append(rot)
        finally:
            scene.frame_set(orig_frame)

        # 2. Detect anomalies and build diagnostics
        props.items.clear()
        props.active_index = -1

        num_frames = f_end - f_start + 1
        total_items = 0

        for name in bone_names:
            pos_list = positions[name]
            rot_list = rotations[name]
            flagged = []

            for i in range(1, num_frames):
                frame = f_start + i

                # Location Jump
                v_prev = pos_list[i] - pos_list[i - 1]
                dist = v_prev.length
                loc_ratio = (
                    dist / props.loc_jump_threshold
                    if props.check_loc_jump and dist > props.loc_jump_threshold
                    else 0.0
                )

                # Location Pop (acceleration / direction reversal)
                accel = 0.0
                dir_change_deg = 0.0
                pop_ratio = 0.0
                if props.check_loc_pop and i < num_frames - 1:
                    v_next = pos_list[i + 1] - pos_list[i]
                    accel = (v_next - v_prev).length
                    if accel > props.loc_pop_threshold:
                        pop_ratio = accel / props.loc_pop_threshold
                        if v_prev.length > 1e-4 and v_next.length > 1e-4:
                            dir_change_deg = math.degrees(v_prev.angle(v_next))

                # Rotation Jump
                diff_prev = rot_list[i - 1].rotation_difference(rot_list[i])
                ang_deg = math.degrees(diff_prev.angle)
                rot_ratio = (
                    ang_deg / props.rot_jump_threshold
                    if props.check_rot_jump and ang_deg > props.rot_jump_threshold
                    else 0.0
                )

                # Rotation Pop (angular acceleration / reversal)
                rot_accel_deg = 0.0
                rot_pop_ratio = 0.0
                if props.check_rot_pop and i < num_frames - 1:
                    diff_next = rot_list[i].rotation_difference(rot_list[i + 1])
                    rot_accel_deg = math.degrees(diff_prev.rotation_difference(diff_next).angle)
                    if rot_accel_deg > props.rot_pop_threshold:
                        rot_pop_ratio = rot_accel_deg / props.rot_pop_threshold

                severity = max(loc_ratio, pop_ratio, rot_ratio, rot_pop_ratio)
                if severity > 0.0:
                    rot_axis_label = _dominant_axis(diff_prev.axis) if ang_deg > 1e-3 else "N/A"
                    flagged.append({
                        "frame": frame,
                        "severity": severity,
                        "dist": dist,
                        "loc_ratio": loc_ratio,
                        "loc_axis": _dominant_axis(v_prev),
                        "accel": accel,
                        "pop_ratio": pop_ratio,
                        "dir_change_deg": dir_change_deg,
                        "ang_deg": ang_deg,
                        "rot_ratio": rot_ratio,
                        "rot_axis": rot_axis_label,
                        "rot_accel_deg": rot_accel_deg,
                        "rot_pop_ratio": rot_pop_ratio,
                    })

            if not flagged:
                continue

            # Group nearby frames into ranges
            groups = []
            cur_group = [flagged[0]]
            for entry in flagged[1:]:
                if entry["frame"] - cur_group[-1]["frame"] <= props.merge_gap:
                    cur_group.append(entry)
                else:
                    groups.append(cur_group)
                    cur_group = [entry]
            groups.append(cur_group)

            for group in groups:
                g_start = group[0]["frame"]
                g_end = group[-1]["frame"]
                peak = max(group, key=lambda e: e["severity"])

                metrics = []
                hints = []

                if peak["rot_ratio"] > 0:
                    metrics.append(
                        f"Rot Jump: {peak['ang_deg']:.1f}° around {peak['rot_axis']} "
                        f"({peak['rot_ratio']:.1f}x limit)"
                    )
                    if peak["ang_deg"] >= 120.0:
                        hints.append(
                            "Likely a 180° flip or gimbal snap. Check Rotation F-Curves "
                            "and run Discontinuity (Euler) Filter or check IK pole flipping."
                        )
                    else:
                        hints.append(
                            "Sudden twist or rotation snap. Check Rotation F-Curves "
                            "for a steep step or mistimed keyframe."
                        )

                if peak["rot_pop_ratio"] > 0:
                    metrics.append(
                        f"Rot Pop: {peak['rot_accel_deg']:.1f}°/f² change "
                        f"({peak['rot_pop_ratio']:.1f}x limit)"
                    )
                    hints.append(
                        "Abrupt rotational hitch or reversal. Check Rotation F-Curve "
                        "handles for sharp corners or inconsistent easing."
                    )

                if peak["loc_ratio"] > 0:
                    metrics.append(
                        f"Loc Jump: {peak['dist']:.3f}m along {peak['loc_axis']} "
                        f"({peak['loc_ratio']:.1f}x limit)"
                    )
                    hints.append(
                        f"Bone teleports or moves too fast along {peak['loc_axis']}. "
                        "Check Location curves or parent/IK space switches."
                    )

                if peak["pop_ratio"] > 0:
                    if peak["dir_change_deg"] >= 75.0:
                        metrics.append(
                            f"Loc Pop: {peak['accel']:.3f}m/f² "
                            f"(sharp {peak['dir_change_deg']:.0f}° turn)"
                        )
                        hints.append(
                            "Sharp corner or sudden reversal on the motion path. "
                            "Smooth the arc or check for a stray/unaligned keyframe."
                        )
                    else:
                        metrics.append(
                            f"Loc Pop: {peak['accel']:.3f}m/f² "
                            f"({peak['pop_ratio']:.1f}x limit)"
                        )
                        hints.append(
                            "Abrupt stop, start, or spacing hitch. "
                            "Check tangent handles in Graph Editor for broken/steep easing."
                        )

                # Choose headline title based on highest severity
                scores = {
                    "rot_jump": peak["rot_ratio"],
                    "rot_pop": peak["rot_pop_ratio"],
                    "loc_jump": peak["loc_ratio"],
                    "loc_pop": peak["pop_ratio"],
                }
                worst_kind = max(scores, key=scores.get)
                if worst_kind == "rot_jump":
                    title = "Rotation Flip / Snap" if peak["ang_deg"] >= 120.0 else "Abrupt Rotation Jump"
                elif worst_kind == "rot_pop":
                    title = "Rotation Pop / Reversal"
                elif worst_kind == "loc_jump":
                    title = "Sudden Position Jump"
                else:
                    title = "Sharp Direction Reversal" if peak["dir_change_deg"] >= 75.0 else "Abrupt Speed Pop"

                item = props.items.add()
                item.armature_name = arm.name
                item.bone_name = name
                item.frame_start = g_start
                item.frame_end = g_end
                item.peak_frame = peak["frame"]
                item.frames_label = f"F{g_start}" if g_start == g_end else f"F{g_start}–{g_end}"
                item.issue_title = title
                item.metrics_text = "\n".join(metrics)
                item.guidance_text = "\n".join(hints)
                total_items += 1

        if total_items == 0:
            self.report({'INFO'}, "No motion path issues detected.")
        else:
            self.report({'WARNING'}, f"Found {total_items} range(s) to check.")

        return {'FINISHED'}


class PATHANALYZER_OT_jump_peak(Operator):
    """Jump playhead to the exact peak frame and re-frame animation editors"""
    bl_idname = "pose.path_analyzer_jump_peak"
    bl_label = "Jump to Peak Frame"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props = context.scene.path_analyzer
        if 0 <= props.active_index < len(props.items):
            _focus_issue(context, props.items[props.active_index])
        return {'FINISHED'}


class PATHANALYZER_OT_clear(Operator):
    """Clear the analyzed issues list"""
    bl_idname = "pose.path_analyzer_clear"
    bl_label = "Clear List"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props = context.scene.path_analyzer
        props.items.clear()
        props.active_index = -1
        return {'FINISHED'}


class PATHANALYZER_OT_clear_preview(Operator):
    """Disable the scene preview range"""
    bl_idname = "pose.path_analyzer_clear_preview"
    bl_label = "Reset Preview"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        context.scene.use_preview_range = False
        return {'FINISHED'}


# -------------------------------------------------------------------------
# UI
# -------------------------------------------------------------------------

class PATHANALYZER_UL_issues(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            split = layout.split(factor=0.60, align=True)
            split.label(text=item.bone_name, icon='BONE_DATA')
            split.label(text=item.frames_label, icon='TIME')
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text=item.frames_label, icon='BONE_DATA')


class VIEW3D_PT_path_analyzer(Panel):
    bl_label = "Path Analyzer"
    bl_idname = "VIEW3D_PT_path_analyzer"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Animation"

    def draw(self, context):
        layout = self.layout
        props = context.scene.path_analyzer

        # Analyze button
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator(PATHANALYZER_OT_analyze.bl_idname, icon='GRAPH')

        # Issues list
        if len(props.items) > 0:
            layout.template_list(
                "PATHANALYZER_UL_issues",
                "",
                props,
                "items",
                props,
                "active_index",
                rows=5,
            )

            # Detailed diagnostic box for the selected item
            if 0 <= props.active_index < len(props.items):
                active_item = props.items[props.active_index]
                box = layout.box()

                header = box.row(align=True)
                header.label(text=active_item.issue_title, icon='ERROR')
                header.operator(
                    PATHANALYZER_OT_jump_peak.bl_idname,
                    text=f"F{active_item.peak_frame}",
                    icon='PLAY',
                )

                col = box.column(align=True)
                col.label(text=f"Bone: {active_item.bone_name} ({active_item.frames_label})")
                col.separator(factor=0.5)

                col.label(text="Measured Spike:", icon='DRIVER_DISTANCE')
                _draw_wrapped_lines(col, active_item.metrics_text, width=38)

                col.separator(factor=0.5)
                col.label(text="What to Look For:", icon='INFO')
                _draw_wrapped_lines(col, active_item.guidance_text, width=38)

            row = layout.row(align=True)
            row.operator(PATHANALYZER_OT_clear.bl_idname, icon='TRASH')
            if context.scene.use_preview_range:
                row.operator(PATHANALYZER_OT_clear_preview.bl_idname, icon='PREVIEW_RANGE')
        else:
            layout.label(text="No issues listed.", icon='CHECKMARK')

        # What to check (toggles + thresholds)
        box = layout.box()
        box.label(text="Checks", icon='CHECKMARK')
        col = box.column(align=True)

        for toggle_prop, thresh_prop in (
            ("check_loc_jump", "loc_jump_threshold"),
            ("check_loc_pop", "loc_pop_threshold"),
            ("check_rot_jump", "rot_jump_threshold"),
            ("check_rot_pop", "rot_pop_threshold"),
        ):
            row = col.row(align=True)
            row.prop(props, toggle_prop, text="")
            sub = row.row(align=True)
            sub.enabled = getattr(props, toggle_prop)
            sub.prop(props, thresh_prop)

        # General settings
        box = layout.box()
        box.label(text="Settings", icon='PREFERENCES')
        col = box.column(align=True)
        col.prop(props, "sample_point")
        col.prop(props, "merge_gap")
        col.prop(props, "preview_padding")
        col.prop(props, "use_preview_range")
        col.prop(props, "auto_frame_editors")


# -------------------------------------------------------------------------
# Registration
# -------------------------------------------------------------------------

classes = (
    PATHANALYZER_PG_item,
    PATHANALYZER_PG_settings,
    PATHANALYZER_OT_analyze,
    PATHANALYZER_OT_jump_peak,
    PATHANALYZER_OT_clear,
    PATHANALYZER_OT_clear_preview,
    PATHANALYZER_UL_issues,
    VIEW3D_PT_path_analyzer,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.path_analyzer = PointerProperty(type=PATHANALYZER_PG_settings)


def unregister():
    del bpy.types.Scene.path_analyzer
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()