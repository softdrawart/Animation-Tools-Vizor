
import bpy

TMP_TAG = "is_tmp_motion_empty"


def get_tmp_empties(context):
    """Return all temporary motion tracking empties in the current scene."""
    return [obj for obj in context.scene.objects if obj.get(TMP_TAG)]


class TMPMOTION_OT_add_empty(bpy.types.Operator):
    """Add a temporary empty at the 3D cursor and parent it to the selected pose bone"""
    bl_idname = "tmpmotion.add_empty"
    bl_label = "Add Empty to Pose Bone"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (
            obj is not None
            and obj.type == 'ARMATURE'
            and context.mode == 'POSE'
            and context.selected_pose_bones is not None
            and len(context.selected_pose_bones) == 1
        )

    def execute(self, context):
        rig = context.active_object
        prev_mode = rig.mode
        pose_bone = context.selected_pose_bones[0]
        bone_name = pose_bone.name

        # Create the empty at the 3D cursor
        empty_name = f"TMP_Motion_{bone_name}"
        empty = bpy.data.objects.new(empty_name, None)
        empty.empty_display_type = 'PLAIN_AXES'
        empty.empty_display_size = 0.2
        empty.location = context.scene.cursor.location.copy()
        empty[TMP_TAG] = True
        context.collection.objects.link(empty)

        # Switch to Object mode to parent the empty to the bone
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='DESELECT')

        empty.select_set(True)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        rig.data.bones.active = rig.data.bones[bone_name]

        bpy.ops.object.parent_set(type='BONE', keep_transform=True)

        # Restore selection and revert to the rig's previous mode (Pose/Edit)
        bpy.ops.object.select_all(action='DESELECT')
        rig.select_set(True)
        context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode=prev_mode)

        self.report({'INFO'}, f"Created '{empty.name}' parented to '{bone_name}'")
        return {'FINISHED'}


class TMPMOTION_OT_calculate_paths(bpy.types.Operator):
    """Calculate motion paths for all temporary motion tracking empties"""
    bl_idname = "tmpmotion.calculate_paths"
    bl_label = "Calculate Motion Paths"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return len(get_tmp_empties(context)) > 0

    def execute(self, context):
        empties = get_tmp_empties(context)
        prev_active = context.active_object
        prev_mode = prev_active.mode if prev_active else 'OBJECT'
        prev_selected = list(context.selected_objects)

        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        bpy.ops.object.select_all(action='DESELECT')
        for emp in empties:
            emp.select_set(True)
        context.view_layer.objects.active = empties[0]

        # Blender 3.2+ uses display_type and range; fallback for older versions
        try:
            bpy.ops.object.paths_calculate(display_type='RANGE', range='SCENE')
        except TypeError:
            scene = context.scene
            bpy.ops.object.paths_calculate(
                start_frame=scene.frame_start,
                end_frame=scene.frame_end,
            )

        # Restore previous selection and mode
        bpy.ops.object.select_all(action='DESELECT')
        for obj in prev_selected:
            if obj.name in context.scene.objects:
                obj.select_set(True)
        if prev_active and prev_active.name in context.scene.objects:
            context.view_layer.objects.active = prev_active
            if prev_mode != 'OBJECT':
                bpy.ops.object.mode_set(mode=prev_mode)

        self.report({'INFO'}, f"Calculated motion paths for {len(empties)} empty(s)")
        return {'FINISHED'}


class TMPMOTION_OT_remove_empties(bpy.types.Operator):
    """Remove all temporary motion tracking empties from the scene"""
    bl_idname = "tmpmotion.remove_empties"
    bl_label = "Remove All Tmp Empties"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return len(get_tmp_empties(context)) > 0

    def execute(self, context):
        empties = get_tmp_empties(context)
        count = len(empties)

        for emp in empties:
            bpy.data.objects.remove(emp, do_unlink=True)

        self.report({'INFO'}, f"Removed {count} temporary empty(s)")
        return {'FINISHED'}


class TMPMOTION_PT_panel(bpy.types.Panel):
    bl_label = "Tmp Motion Tracking"
    bl_idname = "TMPMOTION_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Animation"

    def draw(self, context):
        layout = self.layout
        empties = get_tmp_empties(context)

        col = layout.column(align=True)
        col.operator("tmpmotion.add_empty", icon='EMPTY_AXIS')

        layout.separator()

        col = layout.column(align=True)
        col.label(text=f"Active Tmp Empties: {len(empties)}")
        col.operator("tmpmotion.calculate_paths", icon='ANIM_DATA')
        col.operator("tmpmotion.remove_empties", icon='TRASH')


classes = (
    TMPMOTION_OT_add_empty,
    TMPMOTION_OT_calculate_paths,
    TMPMOTION_OT_remove_empties,
    TMPMOTION_PT_panel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()