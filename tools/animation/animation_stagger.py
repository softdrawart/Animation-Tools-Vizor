
import bpy


def get_fcurves_collection(anim_data):
    """Safely retrieve the writable F-Curves collection for Blender 4.x and 5.0+ Slotted Actions."""
    action = anim_data.action
    if hasattr(action, "layers"):
        slot = getattr(anim_data, "action_slot", None)
        for layer in action.layers:
            for strip in layer.strips:
                if slot and hasattr(strip, "channelbag"):
                    cb = strip.channelbag(slot)
                    if cb:
                        return cb.fcurves
                if getattr(strip, "channelbags", None):
                    return strip.channelbags[0].fcurves
    elif hasattr(action, "fcurves"):
        return action.fcurves
    return None


def get_rest_value(data_path, array_index):
    """Return the neutral rest value for a transform channel so fading scales toward rest."""
    if data_path.endswith(".scale"):
        return 1.0
    if data_path.endswith(".rotation_quaternion") and array_index == 0:
        return 1.0  # Quaternion W component rests at 1.0
    return 0.0


def get_pose_channel_value(pbone, data_path, array_index):
    """Read the current pose value of a bone for a given transform data_path and axis index."""
    if data_path.endswith(".location"):
        return pbone.location[array_index]
    if data_path.endswith(".rotation_euler"):
        return pbone.rotation_euler[array_index]
    if data_path.endswith(".rotation_quaternion"):
        return pbone.rotation_quaternion[array_index]
    if data_path.endswith(".rotation_axis_angle"):
        return pbone.rotation_axis_angle[array_index]
    if data_path.endswith(".scale"):
        return pbone.scale[array_index]
    return get_rest_value(data_path, array_index)


def apply_fade(value, rest_value, multiplier):
    return rest_value + (value - rest_value) * multiplier


class ANIM_OT_copy_stagger_fade(bpy.types.Operator):
    bl_idname = "anim.copy_stagger_fade"
    bl_label = "Copy, Stagger & Fade Animation"
    bl_description = (
        "Copy animation from the active bone to selected bones sorted by distance, "
        "applying frame offset, value dissipation, and axis filtering"
    )
    bl_options = {'REGISTER', 'UNDO'}

    override_animation: bpy.props.BoolProperty(
        name="Override Animation",
        description=(
            "Replace existing animation on selected bones with the active bone's animation "
            "for the enabled axes. Disable to only offset and fade existing animation"
        ),
        default=True,
    )

    with_offset: bpy.props.BoolProperty(
        name="With Offset",
        description=(
            "Preserve each selected bone's frame-0 pose and apply the active bone's motion "
            "as an offset on top of it (ignored when Override Animation is off)"
        ),
        default=False,
    )

    offset_amount: bpy.props.FloatProperty(
        name="Offset Frames",
        description="Frames to shift each successive bone by distance (0 = no offset)",
        default=1.0,
    )

    fade_factor: bpy.props.FloatProperty(
        name="Fade Factor",
        description="Multiplier applied per bone step to dissipate animation (e.g. 0.5 halves each step)",
        default=0.5,
        soft_min=0.0,
        soft_max=2.0,
    )

    location_axes: bpy.props.BoolVectorProperty(
        name="Location",
        description="Location axes to copy/adjust",
        size=3,
        subtype='XYZ',
        default=(True, True, True),
    )

    rotation_axes: bpy.props.BoolVectorProperty(
        name="Rotation",
        description="Rotation axes to copy/adjust",
        size=3,
        subtype='XYZ',
        default=(True, True, True),
    )

    @classmethod
    def poll(cls, context):
        return (
            context.active_object
            and context.active_object.type == 'ARMATURE'
            and context.mode == 'POSE'
        )

    def is_curve_enabled(self, data_path, array_index):
        """Check whether an F-Curve matches the user's selected Location/Rotation axes."""
        if data_path.endswith(".location"):
            return 0 <= array_index < 3 and self.location_axes[array_index]
        if data_path.endswith(".rotation_euler"):
            return 0 <= array_index < 3 and self.rotation_axes[array_index]
        if data_path.endswith(".rotation_quaternion") or data_path.endswith(".rotation_axis_angle"):
            if array_index == 0:
                return any(self.rotation_axes)  # Keep W channel if any rotation axis is active
            return 1 <= array_index <= 3 and self.rotation_axes[array_index - 1]
        return False

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "override_animation")

        sub = layout.row()
        sub.enabled = self.override_animation
        sub.prop(self, "with_offset")

        layout.prop(self, "offset_amount")
        layout.prop(self, "fade_factor")

        layout.separator()
        row = layout.row(align=True)
        row.label(text="Location:")
        row.prop(self, "location_axes", text="", toggle=True)

        row = layout.row(align=True)
        row.label(text="Rotation:")
        row.prop(self, "rotation_axes", text="", toggle=True)

    def execute(self, context):
        obj = context.active_object
        anim_data = obj.animation_data

        if not anim_data or not anim_data.action:
            self.report({'WARNING'}, "No animation data found on the active armature.")
            return {'CANCELLED'}

        if not any(self.location_axes) and not any(self.rotation_axes):
            self.report({'WARNING'}, "Enable at least one Location or Rotation axis.")
            return {'CANCELLED'}

        active_bone = context.active_pose_bone
        if not active_bone:
            self.report({'WARNING'}, "No active bone. Select target bones, then the animated active bone last.")
            return {'CANCELLED'}

        target_bones = [b for b in context.selected_pose_bones if b != active_bone]
        if not target_bones:
            self.report({'WARNING'}, "Select at least one other bone besides the active bone.")
            return {'CANCELLED'}

        fcurves = get_fcurves_collection(anim_data)
        if fcurves is None:
            self.report({'WARNING'}, "Could not access F-Curves on the active action.")
            return {'CANCELLED'}

        # Sort target bones by distance from the active bone (closest first)
        target_bones.sort(key=lambda b: (b.head - active_bone.head).length)

        active_prefix = f'pose.bones["{active_bone.name}"].'
        source_curves = [
            fc for fc in fcurves
            if fc.data_path.startswith(active_prefix)
            and self.is_curve_enabled(fc.data_path, fc.array_index)
        ]

        if self.override_animation and not source_curves:
            self.report(
                {'WARNING'},
                f'Active bone "{active_bone.name}" has no animation on the selected axes.',
            )
            return {'CANCELLED'}

        processed_count = 0

        for step_index, pbone in enumerate(target_bones, start=1):
            shift = step_index * self.offset_amount
            multiplier = self.fade_factor ** step_index
            target_prefix = f'pose.bones["{pbone.name}"].'

            if self.override_animation:
                # Find existing enabled curves on the target bone
                existing = [
                    fc for fc in fcurves
                    if fc.data_path.startswith(target_prefix)
                    and self.is_curve_enabled(fc.data_path, fc.array_index)
                ]

                # Capture frame-0 pose values before removing existing curves
                target_frame0_vals = {}
                if self.with_offset:
                    existing_map = {(fc.data_path, fc.array_index): fc for fc in existing}
                    for src_fc in source_curves:
                        new_path = src_fc.data_path.replace(active_prefix, target_prefix, 1)
                        key = (new_path, src_fc.array_index)
                        if key in existing_map:
                            target_frame0_vals[key] = existing_map[key].evaluate(0.0)
                        else:
                            target_frame0_vals[key] = get_pose_channel_value(
                                pbone, new_path, src_fc.array_index
                            )

                for fc in existing:
                    fcurves.remove(fc)

                # Copy enabled curves from active bone with offset and fade
                for src_fc in source_curves:
                    new_path = src_fc.data_path.replace(active_prefix, target_prefix, 1)
                    try:
                        new_fc = fcurves.new(
                            data_path=new_path,
                            index=src_fc.array_index,
                            action_group=pbone.name,
                        )
                    except TypeError:
                        new_fc = fcurves.new(data_path=new_path, index=src_fc.array_index)

                    if self.with_offset:
                        target_base = target_frame0_vals[(new_path, src_fc.array_index)]
                        active_base = src_fc.evaluate(0.0)
                    else:
                        rest_val = get_rest_value(new_path, src_fc.array_index)

                    new_fc.keyframe_points.add(len(src_fc.keyframe_points))

                    for src_kp, dst_kp in zip(src_fc.keyframe_points, new_fc.keyframe_points):
                        dst_kp.interpolation = src_kp.interpolation
                        dst_kp.easing = src_kp.easing
                        dst_kp.handle_left_type = src_kp.handle_left_type
                        dst_kp.handle_right_type = src_kp.handle_right_type

                        dst_kp.co.x = src_kp.co.x + shift
                        dst_kp.handle_left.x = src_kp.handle_left.x + shift
                        dst_kp.handle_right.x = src_kp.handle_right.x + shift

                        if self.with_offset:
                            dst_kp.co.y = target_base + (src_kp.co.y - active_base) * multiplier
                            dst_kp.handle_left.y = target_base + (src_kp.handle_left.y - active_base) * multiplier
                            dst_kp.handle_right.y = target_base + (src_kp.handle_right.y - active_base) * multiplier
                        else:
                            dst_kp.co.y = apply_fade(src_kp.co.y, rest_val, multiplier)
                            dst_kp.handle_left.y = apply_fade(src_kp.handle_left.y, rest_val, multiplier)
                            dst_kp.handle_right.y = apply_fade(src_kp.handle_right.y, rest_val, multiplier)

                    new_fc.update()

                processed_count += 1
            else:
                # Ignore with_offset; only offset and fade existing enabled curves
                bone_curves = [
                    fc for fc in fcurves
                    if fc.data_path.startswith(target_prefix)
                    and self.is_curve_enabled(fc.data_path, fc.array_index)
                ]
                if not bone_curves:
                    continue

                for fc in bone_curves:
                    rest_val = get_rest_value(fc.data_path, fc.array_index)
                    for kp in fc.keyframe_points:
                        kp.co.x += shift
                        kp.co.y = apply_fade(kp.co.y, rest_val, multiplier)

                        kp.handle_left.x += shift
                        kp.handle_left.y = apply_fade(kp.handle_left.y, rest_val, multiplier)

                        kp.handle_right.x += shift
                        kp.handle_right.y = apply_fade(kp.handle_right.y, rest_val, multiplier)
                    fc.update()

                processed_count += 1

        mode_str = "Copied & faded" if self.override_animation else "Adjusted"
        self.report(
            {'INFO'},
            f"{mode_str} {processed_count} bones (offset: {self.offset_amount}, fade: {self.fade_factor}).",
        )
        return {'FINISHED'}


class ANIM_PT_stagger_panel(bpy.types.Panel):
    bl_label = "Anim Stagger & Fade"
    bl_idname = "ANIM_PT_stagger_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Animation'

    def draw(self, context):
        layout = self.layout
        if context.mode != 'POSE':
            layout.label(text="Enter Pose Mode to use.")
            return

        layout.operator("anim.copy_stagger_fade", text="Copy / Stagger / Fade")


def register():
    bpy.utils.register_class(ANIM_OT_copy_stagger_fade)
    bpy.utils.register_class(ANIM_PT_stagger_panel)


def unregister():
    bpy.utils.unregister_class(ANIM_PT_stagger_panel)
    bpy.utils.unregister_class(ANIM_OT_copy_stagger_fade)


if __name__ == "__main__":
    register()