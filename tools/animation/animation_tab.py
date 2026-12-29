import bpy, bmesh
from mathutils import Vector, kdtree
import math, os
from .utils import get_all_fcurves, find_fcurve, remove_fcurve

######################################################
# Panel

class VIZOR_ANIMATION_PT_VIZOR(bpy.types.Panel):
    bl_idname = 'VIZOR_ANIMATION_PT_VIZOR'
    bl_label = 'Vizor Animation Panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Animation'

    def draw(self, context):
        layout = self.layout

        # --- ANIMATION & NLA ---
        layout.label(text="Animation & NLA", icon='ACTION')
        box = layout.box()
        
        row = box.row()
        row.operator(ANIM_OT_clean_bone_channels_VIZOR.bl_idname, text="Clean Channels")
        row.operator(CLEAR_MISSING_CHANNELS_OT_VIZOR.bl_idname, text="Missing Chans")

        row = box.row()
        row.operator_menu_enum(
            CLAMP_FCURVE_HANDLES_OT_VIZOR.bl_idname,
            "scope",
            text="Auto-Clamp Handles",
        )
        
        row = box.row()
        row.operator(OFFSET_KEYFRAMES_OT_VIZOR.bl_idname, text="Offset Keys")
        row.operator(SCALE_ANIMATION_OT_VIZOR.bl_idname, text="Scale Anim")
        
        row = box.row()
        row.operator(POSE_SwapAnimationChannels_OT_VIZOR.bl_idname, text="Swap Chans")
        row.operator(POSE_OT_MaintainVolumeAnimation_OR_VIZOR.bl_idname, text="Maintain Vol")

        row = box.row()
        row.operator(COPY_NLA_OT_VIZOR.bl_idname, text="Copy NLA")
        row.operator(NLA_SetPreviewRangeToStrips_OT_VIZOR.bl_idname, text="Set Preview")
        
        row = box.row()
        row.operator(ResetIKStretch_OT_VIZOR.bl_idname, text="Reset NLA IK")

        # --- UTILITY & CLEANUP ---
        layout.label(text="Utility & Cleanup", icon='MODIFIER')
        box = layout.box()
        
        row = box.row()
        row.operator(RESET_TRANSFORM_OT_VIZOR.bl_idname, text="Reset Transform")
        row.operator(COPY_SHAPE_KEYS_OT_VIZOR.bl_idname, text="Copy Shape Keys")
        
        row = box.row()
        row.operator(ADD_SHAPEKEY_FROM_SELECTED_MESH_OT_VIZOR.bl_idname, text="add shapekey from selected mesh")
        
        row = box.row()
        row.operator(FIND_CONCAVE_POLY_OT_VIZOR.bl_idname, text="Find Concave")
        row.operator(CLEAN_UP_SCENE_OT_VIZOR.bl_idname, text="Clean Scene")
        
        row = box.row()
        row.operator(REMOVE_CORRUPTED_PACKED_FILES_OT_VIZOR.bl_idname, text="Rm Bad Images")
        row.operator(IMAGE_downscale_all_OT_VIZOR.bl_idname, text="Downscale Imgs")

        row = box.row()
        row.operator(ANIM_OT_space_keys_evenly.bl_idname, text="Space Keys Evenly")
        
        
        
        
        
######################################################
# Operators

class NLA_SetPreviewRangeToStrips_OT_VIZOR(bpy.types.Operator):
    """Set the Scene Preview Range to match the span of selected NLA strips"""
    bl_idname = "nla.set_preview_range_to_selected"
    bl_label = "Set Preview Range to Selected"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        # Only enable button if there is an active armature object
        return context.active_object and context.active_object.type == 'ARMATURE'

    def execute(self, context):
        obj = context.active_object
        
        if not obj.animation_data or not obj.animation_data.nla_tracks:
            self.report({'WARNING'}, "No NLA tracks found on active object")
            return {'CANCELLED'}

        # Collect all selected strips across all tracks
        selected_strips = []
        for track in obj.animation_data.nla_tracks:
            for strip in track.strips:
                if strip.select:
                    selected_strips.append(strip)

        if not selected_strips:
            self.report({'WARNING'}, "No NLA strips selected")
            return {'CANCELLED'}

        # Calculate the min start and max end
        start_frame = min(s.frame_start for s in selected_strips)
        end_frame = max(s.frame_end for s in selected_strips)

        # Apply to scene preview range
        scene = context.scene
        scene.use_preview_range = True
        scene.frame_preview_start = int(start_frame)
        scene.frame_preview_end = int(end_frame)

        self.report({'INFO'}, f"Range set: {scene.frame_preview_start} to {scene.frame_preview_end}")
        return {'FINISHED'}

class IMAGE_downscale_all_OT_VIZOR(bpy.types.Operator):
    """Downscale all external images to a maximum resolution and overwrite them"""
    bl_label = "Downscale All Textures"
    bl_idname = "image.downscale_all"
    bl_options = {'REGISTER', 'UNDO'}

    max_size: bpy.props.IntProperty(
        name="Max Resolution",
        description="The maximum width or height for any texture",
        default=1024,
        min=1,
        soft_min=128
    )

    @classmethod
    def poll(cls, context):
        # 1. Check if Auto-pack is ON (The user requested it be OFF)
        if bpy.data.use_autopack:
            cls.poll_message_set("Operation cancelled: Disable 'Automatically Pack Resources' in File > External Data.")
            return False

        # 2. Check if any images are packed or missing
        for img in bpy.data.images:
            if img.source == 'FILE':
                # Check if packed
                if img.packed_file:
                    cls.poll_message_set(f"Operation cancelled: Image '{img.name}' is packed. Unpack all files first.")
                    return False
                
                # Check if file exists/is not corrupt (size 0,0 indicates a bad load)
                if img.size[0] == 0 or img.size[1] == 0:
                    cls.poll_message_set(f"Operation cancelled: Image '{img.name}' is corrupt or missing.")
                    return False
        
        return True

    def execute(self, context):
        processed_count = 0
        error_count = 0

        for image in bpy.data.images:
            # Only process external files, ignore render results/generated textures
            if image.source == 'FILE' and image.filepath:
                
                width, height = image.size[0], image.size[1]
                current_max = max(width, height)

                if current_max > self.max_size:
                    # Calculate new dimensions preserving aspect ratio
                    ratio = self.max_size / current_max
                    new_width = int(width * ratio)
                    new_height = int(height * ratio)

                    self.report({'INFO'}, f"Resizing '{image.name}' to {new_width}x{new_height}")

                    try:
                        # Scale the image in Blender's memory
                        image.scale(new_width, new_height)

                        # Determine file format for saving
                        ext = os.path.splitext(image.filepath)[1].lower()
                        if ext in ['.jpg', '.jpeg']:
                            image.file_format = 'JPEG'
                        elif ext == '.png':
                            image.file_format = 'PNG'
                        elif ext == '.tga':
                            image.file_format = 'TARGA'
                        elif ext == '.tiff':
                            image.file_format = 'TIFF'
                        
                        # Save the scaled image back to the original path
                        image.save()
                        processed_count += 1

                    except Exception as e:
                        self.report({'ERROR'}, f"Failed to save {image.name}: {str(e)}")
                        error_count += 1

        self.report({'INFO'}, f"Processed {processed_count} images. Errors: {error_count}")
        return {'FINISHED'}

class POSE_SwapAnimationChannels_OT_VIZOR(bpy.types.Operator):
    """Swap existing animation F-Curves between two channels for selected bones"""
    bl_idname = "pose.swap_animation_channels"
    bl_label = "Swap Bone Channels"
    bl_options = {'REGISTER', 'UNDO'}

    transform_type: bpy.props.EnumProperty(
        name="Transform",
        items=[
            ('location', "Location", "Swap Location (XYZ)"),
            ('rotation_euler', "Rotation (Euler)", "Swap Euler (XYZ)"),
            ('rotation_quaternion', "Rotation (Quaternion)", "Swap Quaternion (WXYZ)"),
            ('scale', "Scale", "Swap Scale (XYZ)")
        ],
        default='location'
    )

    channel_a: bpy.props.EnumProperty(
        name="Channel A",
        items=[('0', "0", ""), ('1', "1", ""), ('2', "2", ""), ('3', "3", "")]
    )

    channel_b: bpy.props.EnumProperty(
        name="Channel B",
        items=[('0', "0", ""), ('1', "1", ""), ('2', "2", ""), ('3', "3", "")],
        default='1'
    )

    flip_a: bpy.props.BoolProperty(name="Flip A", description="Multiply A's values by -1", default=False)
    flip_b: bpy.props.BoolProperty(name="Flip B", description="Multiply B's values by -1", default=False)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "transform_type")
        
        is_quat = self.transform_type == 'rotation_quaternion'
        labels = ["W", "X", "Y", "Z"] if is_quat else ["X", "Y", "Z", "N/A"]
        
        box = layout.box()
        # Channel A Row
        row = box.row(align=True)
        row.label(text="Channel A:")
        for i in range(4 if is_quat else 3):
            row.prop_enum(self, "channel_a", str(i), text=labels[i])
        
        # Channel B Row
        row = box.row(align=True)
        row.label(text="Channel B:")
        for i in range(4 if is_quat else 3):
            row.prop_enum(self, "channel_b", str(i), text=labels[i])

        split = layout.split()
        split.prop(self, "flip_a")
        split.prop(self, "flip_b")

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (obj and obj.type == 'ARMATURE' and 
                context.selected_pose_bones and 
                obj.animation_data and obj.animation_data.action)

    def apply_flip(self, fcurve):
        """Multiplies all keyframe values and handles of an F-Curve by -1"""
        for kp in fcurve.keyframe_points:
            kp.co[1] *= -1.0
            kp.handle_left[1] *= -1.0
            kp.handle_right[1] *= -1.0
        fcurve.update()

    def execute(self, context):
        action = context.active_object.animation_data.action
        idx_a = int(self.channel_a)
        idx_b = int(self.channel_b)

        if idx_a == idx_b:
            self.report({'WARNING'}, "Channels are the same.")
            return {'CANCELLED'}

        # Validate index for non-quats
        if self.transform_type != 'rotation_quaternion' and (idx_a > 2 or idx_b > 2):
            self.report({'ERROR'}, "Index 3 (W) is only for Quaternions.")
            return {'CANCELLED'}

        for bone in context.selected_pose_bones:
            data_path = f'pose.bones["{bone.name}"].{self.transform_type}'
            
            # Find existing F-Curves
            f_a = find_fcurve(action, data_path, idx_a)
            f_b = find_fcurve(action, data_path, idx_b)

            if not f_a and not f_b:
                continue

            # 1. Handle Flipping on the existing objects
            if f_a and self.flip_a:
                self.apply_flip(f_a)
            if f_b and self.flip_b:
                self.apply_flip(f_b)

            # 2. Swap the array_index
            # If both exist, we need a temporary index to avoid path collision
            if f_a and f_b:
                f_a.array_index = 99  # Temporary unique index
                f_b.array_index = idx_a
                f_a.array_index = idx_b
            elif f_a:
                # Only A exists, move it to slot B
                f_a.array_index = idx_b
            elif f_b:
                # Only B exists, move it to slot A
                f_b.array_index = idx_a

        # Update the UI and animation system
        context.area.tag_redraw()
        return {'FINISHED'}

class ANIM_OT_clean_bone_channels_VIZOR(bpy.types.Operator):
    """Remove all F-Curve channels except Loc/Rot/Scale for selected bones"""
    bl_idname = "pose.clean_bone_channels"
    bl_label = "Keep Only Transform Channels"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        # Must be in Pose Mode with an active armature and selected bones
        return (context.mode == 'POSE' and 
                context.active_object and 
                context.active_object.type == 'ARMATURE' and 
                context.selected_pose_bones)

    def execute(self, context):
        obj = context.active_object
        if not obj.animation_data or not obj.animation_data.action:
            self.report({'WARNING'}, "No Action found on Armature")
            return {'CANCELLED'}

        action = obj.animation_data.action
        selected_bone_names = [b.name for b in context.selected_pose_bones]
        
        # Transformation keywords to keep
        keep_keywords = ["location", "rotation_quaternion", "rotation_euler", "scale"]
        
        # We iterate backwards to safely remove items from the collection
        fcurves = get_all_fcurves(action)
        initial_count = len(fcurves)
        
        for fcurve in fcurves:
            data_path = fcurve.data_path
            if any(f'pose.bones["{name}"]' in data_path for name in selected_bone_names):
                is_transform = any(k in data_path for k in keep_keywords)
                if not is_transform:
                    remove_fcurve(action, fcurve)

        self.report({'INFO'}, "Cleaned non-transform channels.")

        self.report({'INFO'}, f"Cleaned {initial_count - len(fcurves)} non-transform channels.")
        return {'FINISHED'}


HANDLE_STEEPNESS_FACTOR = 3.0


def _handle_slope_exceeds_segment(keyframe, neighbor, handle):
    frame_delta = neighbor.co.x - keyframe.co.x
    if frame_delta == 0:
        return False

    handle_frame_delta = handle.x - keyframe.co.x
    handle_value_delta = handle.y - keyframe.co.y
    if handle_frame_delta == 0:
        return handle_value_delta != 0

    handle_slope = handle_value_delta / handle_frame_delta
    segment_slope = (neighbor.co.y - keyframe.co.y) / frame_delta
    return abs(handle_slope) > HANDLE_STEEPNESS_FACTOR * abs(segment_slope)


class CLAMP_FCURVE_HANDLES_OT_VIZOR(bpy.types.Operator):
    """Auto-clamp handles over three times steeper than their adjacent segment"""
    bl_idname = "animation.clamp_fcurve_handles"
    bl_label = "Auto-Clamp F-Curve Handles"
    bl_options = {'REGISTER', 'UNDO'}

    scope: bpy.props.EnumProperty(
        name="Affect",
        description="Choose which F-Curve keys to update",
        items=(
            ('ALL', "All Action Keys", "Check handles in every F-Curve of the active Action"),
            ('SELECTED_KEYS', "Selected Keys", "Check handles on selected keys in the active Action"),
            ('SELECTED_BONES', "Selected Bones", "Check handles on keys of selected pose bones"),
        ),
        default='ALL',
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(obj and obj.animation_data and obj.animation_data.action)

    def execute(self, context):
        obj = context.active_object
        action = obj.animation_data.action
        all_fcurves = get_all_fcurves(action)

        if self.scope == 'ALL':
            curves_and_keys = [
                (fcurve, list(range(len(fcurve.keyframe_points))))
                for fcurve in all_fcurves
            ]
        elif self.scope == 'SELECTED_KEYS':
            curves_and_keys = [
                (
                    fcurve,
                    [
                        index
                        for index, keyframe in enumerate(fcurve.keyframe_points)
                        if keyframe.select_control_point
                        or keyframe.select_left_handle
                        or keyframe.select_right_handle
                    ],
                )
                for fcurve in all_fcurves
            ]
            curves_and_keys = [
                (fcurve, indices)
                for fcurve, indices in curves_and_keys
                if indices
            ]
        else:
            selected_bones = context.selected_pose_bones
            if obj.type != 'ARMATURE' or not selected_bones:
                self.report({'WARNING'}, "Select pose bones on an active armature")
                return {'CANCELLED'}

            bone_paths = [bone.path_from_id() for bone in selected_bones]
            curves_and_keys = [
                (fcurve, list(range(len(fcurve.keyframe_points))))
                for fcurve in all_fcurves
                if any(fcurve.data_path.startswith(path) for path in bone_paths)
            ]

        key_count = sum(len(indices) for _, indices in curves_and_keys)
        if key_count == 0:
            self.report({'WARNING'}, "No keyframes found for the selected scope")
            return {'CANCELLED'}

        changed_count = 0
        steep_handle_count = 0
        for fcurve, key_indices in curves_and_keys:
            points = fcurve.keyframe_points
            indexed_keyframes = [
                (index, points[index])
                for index in key_indices
            ]
            handles_to_clamp = []
            for index, keyframe in indexed_keyframes:
                left_is_steep = (
                    index > 0
                    and _handle_slope_exceeds_segment(
                        keyframe, points[index - 1], keyframe.handle_left
                    )
                )
                right_is_steep = (
                    index + 1 < len(points)
                    and _handle_slope_exceeds_segment(
                        keyframe, points[index + 1], keyframe.handle_right
                    )
                )
                steep_handle_count += left_is_steep + right_is_steep
                handles_to_clamp.append(
                    (keyframe, left_is_steep, right_is_steep)
                )

            changed_curve = False
            for keyframe, left_is_steep, right_is_steep in handles_to_clamp:
                changed_keyframe = False
                if left_is_steep and keyframe.handle_left_type != 'AUTO_CLAMPED':
                    keyframe.handle_left_type = 'AUTO_CLAMPED'
                    changed_keyframe = True
                if right_is_steep and keyframe.handle_right_type != 'AUTO_CLAMPED':
                    keyframe.handle_right_type = 'AUTO_CLAMPED'
                    changed_keyframe = True
                if changed_keyframe:
                    changed_count += 1
                    changed_curve = True

            if changed_curve:
                fcurve.update()

        if changed_count:
            self.report(
                {'INFO'},
                f"Auto-clamped {changed_count} of {key_count} keyframes.",
            )
        elif steep_handle_count:
            self.report({'INFO'}, "All steep handles already use Auto Clamped.")
        else:
            self.report(
                {'INFO'},
                f"No scoped handles exceeded the {HANDLE_STEEPNESS_FACTOR:g}x "
                "adjacent-segment slope threshold.",
            )

        return {'FINISHED'}




class RESET_TRANSFORM_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.reset_transforms"
    bl_label = "Reset Geometry Transformation, remove shape keys, and clear parents"
    bl_description = "Reset Geometry Transformation, remove shape keys, and clear parents"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)
    
    def execute(self, context):
        # Get the selected objects
        selected_objects = bpy.context.selected_objects.copy()  # Make a copy of the list
        if not selected_objects:
            print("No objects selected!")
            return {'CANCELLED'}

        for obj in selected_objects:
            hasNodes = False
            modifiers = []
            # Deselect all selected objects and re-select and re-activate the obj
            bpy.ops.object.select_all(action='DESELECT')
            bpy.context.view_layer.objects.active = obj
            obj.select_set(True)
            for mod in obj.modifiers:
                if mod.type == 'NODES':
                    hasNodes = True
                    break
                elif mod.type == 'MIRROR' or mod.type == 'ARMATURE':
                    modifiers.append(mod)
                    print(f"apply {mod.type} on object: {obj.name}")
            if hasNodes:
                # Clear parent
                bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM')
                print(f"clear parent relationship on object: {obj.name}")
                break
            if modifiers:
                # Apply mirror modifiers and shape keys
                for modifier in modifiers:
                    if obj.data.shape_keys:
                        bpy.ops.object.shape_key_remove(all=True, apply_mix=True)
                        print(f"apply shape keys for object: {obj.name}")
                    bpy.ops.object.modifier_apply(modifier=modifier.name)
                    print(f"apply modifier: {modifier.name} for object: {obj.name}")
            # Clear parent
            bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM')
            print(f"clear parent relationship on object: {obj.name}")
            # Apply scale and rotation
            bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
            print(f"apply transforms for object: {obj.name}")
            
        return {'FINISHED'}



class SELECT_VGROUP_BONES_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.select_vgroup_bones"
    bl_label = "select all deformation bones of the mesh"
    bl_description = "select all deformation bones of the mesh"
    bl_options = {'REGISTER', 'UNDO'}
    
    @classmethod
    def poll(cls, context):
        return (len(context.selected_objects) == 2 and 
                any(obj.type == 'ARMATURE' for obj in context.selected_objects) and 
                any(obj.type == 'MESH' for obj in context.selected_objects))
    
    def execute(self, context):
        # Get the selected armature and mesh
        armature = None
        mesh = None
        
        if (len(context.selected_objects) == 2):
            if (context.selected_objects[0].type == 'ARMATURE'):
                armature = context.selected_objects[0]
            elif (context.selected_objects[1].type == 'ARMATURE'):
                armature = context.selected_objects[1]
            if (context.selected_objects[1].type == 'MESH'):
                mesh = context.selected_objects[1]
            elif (context.selected_objects[0].type == 'MESH'):
                mesh = context.selected_objects[0]
            print(f'armature object: {armature.name} and mesh object: {mesh.name} selected!')
        else:
            print('plese select two objects mesh and armature')
            return {'CANCELLED'}
        if (armature and mesh):
            #de-select all pose bones
            bpy.ops.object.select_all(action='DESELECT')
            armature.select_set(True)
            context.view_layer.objects.active = armature
            bpy.ops.object.mode_set(mode='POSE')
            bpy.ops.pose.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')
            bpy.ops.object.select_all(action='DESELECT')
            
            # Loop through the vertex groups
            armature_bones = armature.pose.bones
            for group in mesh.vertex_groups:
                group_name = group.name
                # Check if the bone with the same name as the vertex group exists
                if group_name in armature_bones and armature_bones[group_name].bone.use_deform == True:
                    # Select the bone
                    armature_bones[group_name].bone.select = True
                    print(f'selected pose bone: {group_name}')
            return {'FINISHED'}
        else:
            print('plse select a mesh and armature')
            return {'CANCELLED'}



class COPY_SHAPE_KEYS_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.copy_shape_keys"
    bl_label = "Copy Shape Keys from Active to Selected"
    bl_description = "Copy all shape keys (and drivers) from the active object to the other selected objects"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if len(context.selected_objects) < 2:
            return False
        return all(obj.type == 'MESH' for obj in context.selected_objects)
    
    def execute(self, context):
        source = context.active_object
        dests = [obj for obj in context.selected_objects if obj != source]
        
        if not source.data.shape_keys:
            self.report({'WARNING'}, f"Source object {source.name} has no shape keys!")
            return {'CANCELLED'}

        source_shapes = source.data.shape_keys.key_blocks

        for dest in dests:
            # Ensure destination has Basis
            if not dest.data.shape_keys:
                dest.shape_key_add(name="Basis", from_mix=False)

            dest_shapes = dest.data.shape_keys.key_blocks

            # Copy each shape key (excluding Basis)
            for i in range(1, len(source_shapes)):
                shp = source_shapes[i]
                shp_name = shp.name

                # Overwrite existing shape key if necessary
                if shp_name in dest_shapes:
                    dest.shape_key_remove(dest_shapes[shp_name])

                # Create new shape key on dest
                new_key = dest.shape_key_add(name=shp_name, from_mix=False)
                
                # Copy vertex positions
                new_key.data.foreach_set("co", [co for v in shp.data for co in v.co])

                # Copy mute flag
                new_key.mute = shp.mute

                # ---- Copy driver if exists ----
                if source.data.shape_keys.animation_data:
                    data_path = f'key_blocks["{shp_name}"].value'
                    source_driver = source.data.shape_keys.animation_data.drivers.find(data_path)
                    if source_driver:
                        dest_driver = dest.data.shape_keys.driver_add(data_path).driver
                        dest_driver.expression = source_driver.driver.expression
                        dest_driver.type = source_driver.driver.type

                        for var in source_driver.driver.variables:
                            dest_var = dest_driver.variables.new()
                            dest_var.name = var.name
                            dest_var.type = var.type
                            for i, target in enumerate(var.targets):
                                dest_var.targets[i].id = target.id
                                dest_var.targets[i].data_path = target.data_path
                                dest_var.targets[i].transform_type = target.transform_type
                                dest_var.targets[i].transform_space = target.transform_space

                self.report({'INFO'}, f"Copied Shape Key {shp_name} to {dest.name}")

            # Disable soloing if it was enabled
            if dest.show_only_shape_key:
                dest.show_only_shape_key = False

        return {'FINISHED'}


class ADD_SHAPEKEY_FROM_SELECTED_MESH_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.add_shapekey_from_selected_mesh"
    bl_label = "add shapekey from selected mesh"
    bl_description = "Create a shape key on the active mesh from the other selected mesh"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        selected = context.selected_objects
        return (
            context.mode == 'OBJECT'
            and len(selected) == 2
            and context.active_object in selected
            and all(obj.type == 'MESH' for obj in selected)
        )

    @staticmethod
    def topology_signature(mesh):
        edges = frozenset(
            tuple(sorted(edge.vertices))
            for edge in mesh.edges
        )
        faces = []
        for polygon in mesh.polygons:
            vertices = tuple(polygon.vertices)
            reverse_vertices = tuple(reversed(vertices))
            rotations = [
                sequence[index:] + sequence[:index]
                for sequence in (vertices, reverse_vertices)
                for index in range(len(sequence))
            ]
            faces.append(min(rotations))
        return len(mesh.vertices), edges, tuple(sorted(faces))

    def execute(self, context):
        active = context.active_object
        selected_meshes = context.selected_objects
        if (
            context.mode != 'OBJECT'
            or len(selected_meshes) != 2
            or active not in selected_meshes
            or any(obj.type != 'MESH' for obj in selected_meshes)
        ):
            self.report({'WARNING'}, "Select exactly two mesh objects with one active")
            return {'CANCELLED'}

        source = next(obj for obj in selected_meshes if obj != active)
        if active.data == source.data:
            self.report({'WARNING'}, "The selected objects share mesh data")
            return {'CANCELLED'}

        if self.topology_signature(active.data) != self.topology_signature(source.data):
            self.report({'WARNING'}, "The selected meshes must have matching topology and vertex order")
            return {'CANCELLED'}

        try:
            world_to_active = active.matrix_world.inverted()
        except ValueError:
            self.report({'WARNING'}, "The active mesh has a non-invertible world transform")
            return {'CANCELLED'}

        if not active.data.shape_keys:
            active.shape_key_add(name="Basis", from_mix=False)

        existing_names = {key.name for key in active.data.shape_keys.key_blocks}
        suffix = 1
        shape_key_name = f"{source.name}_{suffix:02d}"
        while shape_key_name in existing_names:
            suffix += 1
            shape_key_name = f"{source.name}_{suffix:02d}"

        shape_key = active.shape_key_add(name=shape_key_name, from_mix=False)
        source_to_active = world_to_active @ source.matrix_world
        for index, vertex in enumerate(source.data.vertices):
            shape_key.data[index].co = source_to_active @ vertex.co

        return {'FINISHED'}


class CLEAR_MISSING_CHANNELS_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.clear_missing_channels"
    bl_label = "clears missing channels from active Armature object"
    bl_description = "clears missing channels from active Armature object"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'ARMATURE' and obj.animation_data and obj.animation_data.action
    
    def execute(self, context):
        # Get the active action in the Action Editor
        action = context.object.animation_data.action

        # Create a list to store the channels to remove
        channels_to_remove = []

        # Iterate over each F-Curve in the action
        fcurves = get_all_fcurves(action)
        for fcurve in fcurves:
            # Check if the RNA data path contains "pose.bones"
            if "pose.bones" in fcurve.data_path:
                # Extract the bone name from the RNA data path
                bone_name = fcurve.data_path.split('"')[1]

                # Check if the bone exists in the armature
                if bone_name not in context.object.pose.bones:
                    channels_to_remove.append(fcurve)

        # Remove the channels with missing pose bones
        for fcurve in channels_to_remove:
            remove_fcurve(action, fcurve)
        return {'FINISHED'}

class OFFSET_KEYFRAMES_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.offset_keyframes"
    bl_label = "offsets selected channels keyframes based on the first keyframe"
    bl_description = "offsets selected channels keyframes based on the first keyframe"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.animation_data and obj.animation_data.action
    
    def execute(self, context):
        # Get the active object
        obj = context.active_object

        # Get the selected channels
        all_fcurves = get_all_fcurves(obj.animation_data.action)
        selected_channels = [f for f in all_fcurves if f.select and f.keyframe_points[0].co[0] == -1 and f.keyframe_points[0].select_control_point]
        
        if selected_channels is None:
            print("plese select animation channels!")
            return {'CANCELLED'}
        
        # Loop through each selected keyframe only if it has more than two keys
        for channel in [channel for channel in selected_channels if len(channel.keyframe_points) > 1]:
            
            # Get the previous keyframe of the current track's channel
            first_keyframe = channel.keyframe_points[0].co[1]
            second_keyframe = channel.keyframe_points[1].co[1]
            
            # Calculate the offset value
            offset = first_keyframe - second_keyframe
            
            # Shift the selected keyframes of that channel by the calculated offset
            for keyframe in channel.keyframe_points[1:]:
                keyframe.co_ui[1] += offset
                
        return {'FINISHED'}

class MIRROR_WEIGHTS_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.mirror_skin_weights"
    bl_label = "mirror all skin weights"
    bl_description = "mirror all skin weights"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'
    
    def execute(self, context):
        # Get the active object (assuming it's a mesh)
        obj = bpy.context.active_object

        if obj.type != 'MESH':
            print(f"Selected object {obj.name} is not a mesh. Aborting.")
            return {'CANCELLED'}

        # Get the mesh data
        mesh = obj.data

        # Create a list to store the vertex group names
        vertex_group_names = [group.name for group in obj.vertex_groups]

        # Loop through the vertex group names
        for old_group_name in vertex_group_names:
            new_group_name = None
            # Check if the group name contains either '.L' or '.R'
            if '.L' in old_group_name:
                new_group_name = old_group_name.replace('.L', '.R')
                if new_group_name in vertex_group_names:
                    continue
            elif '.R' in old_group_name:
                new_group_name = old_group_name.replace('.R', '.L')
                if new_group_name in vertex_group_names:
                    continue
            elif 'Left' in old_group_name:
                new_group_name = old_group_name.replace('Left', 'Right')
                if new_group_name in vertex_group_names:
                    continue
            elif 'Right' in old_group_name:
                new_group_name = old_group_name.replace('Right', 'Left')
                if new_group_name in vertex_group_names:
                    continue
            else:
                continue
                
            # Set the current vertex group as active
            bpy.ops.object.vertex_group_set_active(group=old_group_name)

            # Copy the current vertex group
            bpy.ops.object.vertex_group_copy()

            # Mirror the vertex group using topology
            bpy.ops.object.vertex_group_mirror(use_topology=False)

            # Rename the new mirrored vertex group
            bpy.context.active_object.vertex_groups.active.name = new_group_name
            print(f"Weight group {new_group_name} mirrored and duplicated.")
            
        return {'FINISHED'}


class REMOVE_CORRUPTED_PACKED_FILES_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.remove_corrupted_packed_files_vizor"
    bl_label = "remove corrupted packed files"
    bl_description = "remove corrupted packed files"
    bl_options = {'REGISTER', 'UNDO'}
    
    @classmethod
    def poll(cls, context):
        # Always return True as it operates globally on bpy.data.images
        return True
    
    def execute(self, context):
        # Iterate over all images
        for img in bpy.data.images:
            # Check if the image has no packed files
            if len(img.packed_files) == 0:
                print(f"Deleting corrupted image: {img.name}")
                # Remove the corrupted image
                bpy.data.images.remove(img)
                
        print("Completed cleaning corrupted images.")
        return {'FINISHED'}

class CLEAR_EMMPTY_WEIGHTS_OT_VIZOR(bpy.types.Operator):
    bl_idname = "skin.clear_empty_weights"
    bl_label = "clear empty weights from object"
    bl_description = "clear empty weights from object"
    bl_options = {'REGISTER', 'UNDO'}

    threshold: bpy.props.FloatProperty(default=0, min=0, max=1)

    def find_weights(self, obj):
        maxWeight = {}
        for i in obj.vertex_groups:
            maxWeight[i.index] = 0

        for v in obj.data.vertices:
            for g in v.groups:
                gn = g.group
                w = obj.vertex_groups[gn].weight(v.index)
                if (maxWeight.get(gn) is None or w>maxWeight[gn]):
                    maxWeight[gn] = w
        return maxWeight
    def remove_empty_weights(self, obj):
        maxWeight = self.find_weights(obj)
        # fix bug pointed out by user2859
        ka = []
        ka.extend(maxWeight.keys())
        ka.sort(key=lambda gn: -gn)
        print (ka)
        for gn in ka:
            if maxWeight[gn]<=self.threshold:
                print ("delete %d"%gn)
                obj.vertex_groups.remove(obj.vertex_groups[gn]) # actually remove the group
    
    @classmethod
    def poll(cls, context):
        return context.active_object and any(obj.type == 'MESH' for obj in context.selected_objects)
    
    def execute(self, context):
        obj = context.active_object
        for obj in [obj for obj in context.selected_objects if obj.type=='MESH']:
            self.remove_empty_weights(obj)
        return {'FINISHED'}

class COPY_NLA_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.copy_nla_tracks"
    bl_label = "copy nla tracks from armature"
    bl_description= "copy nla tracks from armature"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context):
        return context.active_object and context.active_object.type == 'ARMATURE' and len([obj for obj in context.selected_objects if obj.type == 'ARMATURE']) >= 2
    
    def copy_nla_tracks(self, target_rig: bpy.types.Object, source_rig: bpy.types.Object):
        if not source_rig or not source_rig.animation_data:
            print(f"Skipping {source_rig.name}, no animation data found")
            return
        
        if not target_rig.animation_data:
            target_rig.animation_data_create()
            print(f"{target_rig.name} created new animation data")
        
        for track in source_rig.animation_data.nla_tracks:
            target_track_index = target_rig.animation_data.nla_tracks.find(track.name)
            
            if target_track_index == -1:
                new_track = target_rig.animation_data.nla_tracks.new()
                new_track.name = track.name
                new_track.mute = track.mute
            else:
                new_track = target_rig.animation_data.nla_tracks[target_track_index]

            # Store existing strip names to avoid duplicates
            existing_strips = {strip.name for strip in new_track.strips}

            for strip in track.strips:
                if strip.name in existing_strips:
                    print(f"-- {target_rig.name}: Strip '{strip.name}' already exists, skipping")
                    continue  # Avoid duplicate strips
                
                try:
                    new_strip = new_track.strips.new(
                        name=strip.name,
                        start=int(strip.frame_start),
                        action=strip.action
                    )
                    new_strip.action_frame_start = strip.action_frame_start
                    new_strip.action_frame_end = strip.action_frame_end
                    new_strip.blend_type = strip.blend_type
                    new_strip.extrapolation = strip.extrapolation
                    new_strip.frame_end = int(strip.frame_end)
                except RuntimeError as e:
                    print(f"!! {target_rig.name}: Failed to add strip '{strip.name}': {e}")
                    continue  # Skip this strip and proceed to the next one

                print(f"-- {target_rig.name}: Strip '{strip.name}' copied")
            
            print(f"- {target_rig.name}: Track '{track.name}' copied")
        
    
    def execute(self, context):
        # Get active rig as the source
        source_rig = context.active_object

        # Get selected armatures (excluding the source)
        target_rigs = [obj for obj in context.selected_objects if obj.type == 'ARMATURE' and obj != source_rig]

        # Copy NLA tracks to target rigs
        for target in target_rigs:
            self.copy_nla_tracks(target, source_rig)
        return {'FINISHED'}



class FIND_CONCAVE_POLY_OT_VIZOR(bpy.types.Operator):
    bl_idname = "modeling.find_convcave"
    bl_label = "find concave poly"
    bl_description = "find concave poly"
    bl_options = {'REGISTER', 'UNDO'}

    def is_concave(self, poly):
        """Check if a polygon is concave by calculating cross products of edge vectors."""
        normal = poly.normal
        verts = [v for v in poly.verts]  # Fix: No need to index bm.verts
        num_verts = len(verts)
        
        if num_verts < 4:
            return False  # Triangles are always convex

        sign = None
        for i in range(num_verts):
            v1 = verts[i].co - verts[i - 1].co
            v2 = verts[(i + 1) % num_verts].co - verts[i].co
            cross = v1.cross(v2).dot(normal)
            
            if sign is None:
                sign = cross > 0
            elif (cross > 0) != sign:
                return True  # Found a concave angle
        return False

    def select_concave_faces(self):
        """Select concave faces in the active object."""
        obj = bpy.context.object
        if obj is None or obj.type != 'MESH':
            print("Select a mesh object")
            return
        
        bm = bmesh.from_edit_mesh(obj.data)
        bm.faces.ensure_lookup_table()

        # Deselect everything first
        for face in bm.faces:
            face.select = False

        # Select concave faces
        concave_found = False
        for face in bm.faces:
            if self.is_concave(face):
                face.select = True
                concave_found = True

        # Update mesh selection
        bmesh.update_edit_mesh(obj.data)

        if concave_found:
            print("Concave faces selected.")
        else:
            print("No concave faces found.")

    @classmethod
    def poll(self, context):
        return bpy.context.selected_objects and bpy.context.object and bpy.context.object.type == 'MESH'

    def execute(self, context):
        bpy.ops.object.mode_set(mode='EDIT')
        self.select_concave_faces()
        return {'FINISHED'}

class SCALE_ANIMATION_OT_VIZOR(bpy.types.Operator):
    """Scale active action after metarig resize and apply scale"""
    bl_idname = "anim.scale_anim"
    bl_label = "Scale Animation"
    bl_description = "Scale Animation"
    bl_options = {'REGISTER', 'UNDO'}

    scale_factor: bpy.props.FloatProperty(
        name="Scale",
        description="By what factor you want to scale the key values",
        default=1.0,
        min=0.0
    )

    @classmethod
    def poll(self, context):
        return context.active_object and context.active_object.type == 'ARMATURE' and context.active_object.animation_data and context.active_object.animation_data.action
    
    def execute(self, context):
        """Scales all location keyframes of an object (or rig) by a given factor."""

        action = context.active_object.animation_data.action

        for fcurve in get_all_fcurves(action):
            # Only affect location channels (X, Y, Z)
            if "location" in fcurve.data_path:
                for keyframe_point in fcurve.keyframe_points:
                    keyframe_point.co.y *= self.scale_factor  # keyframe value
                    keyframe_point.handle_left.y *= self.scale_factor
                    keyframe_point.handle_right.y *= self.scale_factor
        return {'FINISHED'}




class CLEAN_UP_SCENE_OT_VIZOR(bpy.types.Operator):
    bl_idname = "post.clean_up_scene"
    bl_label = "clean up scene from annatation and markers"
    bl_description= "clean up scene from annatation and markers"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context):
        return context.mode == 'OBJECT'
    def execute(self, context):
        import bpy

        # --- Remove all annotations ---
        for annotation in bpy.data.grease_pencils:
            if 'Annotations' in annotation.name:
                bpy.data.grease_pencils.remove(annotation)

        # --- Remove all timeline markers ---
        bpy.context.scene.timeline_markers.clear()

        print("All annotations and timeline markers removed.")

        return {'FINISHED'}

class ResetIKStretch_OT_VIZOR(bpy.types.Operator):
    """Remove IK_Stretch curves from NLA actions, set to 1.0, and key at frame 0"""
    bl_idname = "pose.reset_ik_stretch_nla"
    bl_label = "Reset IK Stretch in NLA Actions"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        # Only run if an armature is active and we are in Pose Mode
        return (context.active_object and 
                context.active_object.type == 'ARMATURE' and 
                context.mode == 'POSE')

    def execute(self, context):
        obj = context.active_object
        sel_bones = context.selected_pose_bones
        prop_name = "IK_Stretch"

        if not sel_bones:
            self.report({'WARNING'}, "No bones selected")
            return {'CANCELLED'}

        if not obj.animation_data or not obj.animation_data.nla_tracks:
            self.report({'WARNING'}, "Armature has no NLA tracks/actions")
            return {'CANCELLED'}

        # 1. Identify all unique actions used in NLA tracks
        nla_actions = set()
        for track in obj.animation_data.nla_tracks:
            for strip in track.strips:
                if strip.action:
                    nla_actions.add(strip.action)

        if not nla_actions:
            self.report({'INFO'}, "No actions found inside NLA strips")
            return {'FINISHED'}

        curves_modified = 0

        # 2. Iterate through actions and selected bones
        for action in nla_actions:
            # 1. Get the identifier for the active armature slot
            slot = action.slots.active
            if not slot:
                continue
            slot_id = slot.identifier

            # 2. Get the Layer and Strip
            if not action.layers:
                action.layers.new(name="Base Layer")
            layer = action.layers[0]

            if not layer.strips:
                layer.strips.new(name="Base Strip", type='KEYFRAME')
            strip = layer.strips[0]

            # 3. Find the ChannelBag for this specific Slot manually
            bag = None
            for b in strip.channelbags:
                if b.slot_identifier == slot_id:
                    bag = b
                    break
            
            # 4. If the bag doesn't exist, create it and assign the identifier
            if not bag:
                bag = strip.channelbags.new()
                bag.slot_identifier = slot_id

            for pbone in sel_bones:
                pbone[prop_name] = 1.0
                data_path = f'pose.bones["{pbone.name}"]["{prop_name}"]'

                # 5. Remove existing F-Curve from this bag
                # fcurves.find() usually works inside the bag
                fcurve = bag.fcurves.find(data_path)
                if fcurve:
                    bag.fcurves.remove(fcurve)

                # 6. Handle Groups (Groups inside bags DO support .get())
                bone_group = bag.groups.get(pbone.name)
                if bone_group is None:
                    bone_group = bag.groups.new(name=pbone.name)

                # 7. Create the new F-Curve
                new_fcurve = bag.fcurves.new(data_path=data_path)
                new_fcurve.group = bone_group
                
                # Insert the keyframe
                new_fcurve.keyframe_points.insert(frame=0, value=1.0)
                curves_modified += 1

        self.report({'INFO'}, f"Processed {curves_modified} channels. Groups created/verified.")
        return {'FINISHED'}

class POSE_OT_MaintainVolumeAnimation_OR_VIZOR(bpy.types.Operator):
    """Maintain bone volume based on primary axis scale keyframes"""
    bl_idname = "pose.maintain_volume_keys"
    bl_label = "Maintain Volume (Keyframes)"
    bl_options = {'REGISTER', 'UNDO'}

    primary_axis: bpy.props.EnumProperty(
        name="Primary Axis",
        description="The axis that drives the scale animation",
        items=[
            ('0', "X", "Use X as primary axis"),
            ('1', "Y", "Use Y as primary axis"),
            ('2', "Z", "Use Z as primary axis"),
        ],
        default='1'
    )

    @classmethod
    def poll(cls, context):
        return context.mode == 'POSE' and context.active_object and context.active_object.type == 'ARMATURE'

    def execute(self, context):
        obj = context.active_object
        selected_bones = context.selected_pose_bones
        
        if not selected_bones:
            self.report({'WARNING'}, "No bones selected")
            return {'CANCELLED'}

        if not obj.animation_data or not obj.animation_data.action:
            self.report({'WARNING'}, "No animation data/action found on armature")
            return {'CANCELLED'}

        action = obj.animation_data.action
        primary_idx = int(self.primary_axis)
        # Determine secondary axes
        secondary_indices = [i for i in range(3) if i != primary_idx]

        all_fcurves = get_all_fcurves(action)
        for bone in selected_bones:
            data_path = f'pose.bones["{bone.name}"].scale'
            
            # 1. Find the primary F-Curve
            primary_fcurve = next((fc for fc in all_fcurves if fc.data_path == data_path and fc.array_index == primary_idx), None)
            
            if not primary_fcurve:
                continue

            # 2. Clear existing keyframes on secondary scale channels
            for s_idx in secondary_indices:
                fc_to_remove = next((fc for fc in all_fcurves if fc.data_path == data_path and fc.array_index == s_idx), None)
                if fc_to_remove:
                    remove_fcurve(action, fc_to_remove)

            # 3. Iterate through primary keyframes and calculate secondary values
            # We collect frame and value pairs first to avoid issues during insertion
            keys_to_add = []
            for kp in primary_fcurve.keyframe_points:
                frame = kp.co[0]
                primary_val = kp.co[1]
                
                # Formula: Primary * Sec * Sec = 1  => Sec = sqrt(1 / Primary)
                # Handle division by zero or negative scales
                if primary_val <= 0:
                    secondary_val = 1.0 
                else:
                    secondary_val = math.sqrt(1.0 / primary_val)
                
                keys_to_add.append((frame, secondary_val))

            # 4. Apply new keyframes
            for frame, val in keys_to_add:
                for s_idx in secondary_indices:
                    bone.scale[s_idx] = val
                    bone.keyframe_insert(data_path="scale", index=s_idx, frame=frame)

        self.report({'INFO'}, "Volume maintained for selected bones.")
        return {'FINISHED'}
def _fcurves_from_action(action, slot=None):
    """Return F-Curves for both Blender <= 4.3 (action.fcurves) and 4.4+/5.0+ (slotted actions)."""
    if action is None:
        return []

    # Legacy API (Blender 3.x - 4.3)
    if hasattr(action, "fcurves"):
        return list(action.fcurves)

    # Slotted Actions API (Blender 4.4+ / 5.0+)
    if slot is not None:
        from bpy_extras import anim_utils
        channelbag = anim_utils.action_get_channelbag_for_slot(action, slot)
        return list(channelbag.fcurves) if channelbag else []

    fcurves = []
    for layer in getattr(action, "layers", ()):
        for strip in getattr(layer, "strips", ()):
            for channelbag in getattr(strip, "channelbags", ()):
                fcurves.extend(channelbag.fcurves)
    return fcurves


def _fcurves_from_anim_data(anim_data):
    if not anim_data or not anim_data.action:
        return []
    slot = getattr(anim_data, "action_slot", None)
    return _fcurves_from_action(anim_data.action, slot)


def _get_target_fcurves(context):
    """Collect editable F-Curves from the Graph Editor or Dope Sheet."""
    # Works directly in the Graph Editor
    editable = getattr(context, "editable_fcurves", None)
    if editable:
        return [fc for fc in editable if not fc.lock]

    # Fallback for Dope Sheet
    fcurves = []
    seen = set()

    def add_curves(curves):
        for fc in curves:
            if not fc.lock and fc not in seen:
                seen.add(fc)
                fcurves.append(fc)

    space = context.space_data
    if space and space.type == 'DOPESHEET_EDITOR':
        if space.mode == 'ACTION' and space.action:
            add_curves(_fcurves_from_action(space.action))
            return fcurves

        only_selected = getattr(space.dopesheet, "show_only_selected", False)
        objects = context.selected_objects if only_selected else context.scene.objects
    else:
        objects = context.selected_objects

    for obj in objects:
        add_curves(_fcurves_from_anim_data(obj.animation_data))
        if obj.data:
            add_curves(_fcurves_from_anim_data(getattr(obj.data, "animation_data", None)))
            shape_keys = getattr(obj.data, "shape_keys", None)
            if shape_keys:
                add_curves(_fcurves_from_anim_data(shape_keys.animation_data))

    return fcurves


class ANIM_OT_space_keys_evenly(bpy.types.Operator):
    """Arrange selected keyframes evenly across their time range"""
    bl_idname = "anim.space_keys_evenly"
    bl_label = "Space Keys Evenly"
    bl_options = {'REGISTER', 'UNDO'}

    def _calc_auto_spacing(self, context):
        for fc in _get_target_fcurves(context):
            selected = [kp for kp in fc.keyframe_points if kp.select_control_point]
            if len(selected) >= 2:
                selected.sort(key=lambda kp: kp.co.x)
                time_range = selected[-1].co.x - selected[0].co.x
                if time_range > 0.0:
                    divisor = (len(selected) - 1) if self.keep_last_frame else len(selected)
                    return time_range / divisor
        return 1.0

    def _on_keep_last_frame_update(self, context):
        self.spacing = self._calc_auto_spacing(context)

    spacing: bpy.props.FloatProperty(
        name="Spacing",
        description="Frame distance between consecutive keyframes",
        default=1.0,
        min=0.001,
        soft_max=100.0,
    )
    keep_last_frame: bpy.props.BoolProperty(
        name="Keep Last Frame",
        description="Divide by (key count - 1) so the last key stays in place instead of dividing by key count",
        default=True,
    )
    snap_to_int: bpy.props.BoolProperty(
        name="Snap to Whole Frames",
        description="Round resulting keyframe positions to the nearest integer frame",
        default=True,
    )

    def invoke(self, context, event):
        # Compute the default spacing once from the current selection
        self.spacing = self._calc_auto_spacing(context)
        return self.execute(context)

    def execute(self, context):
        fcurves = _get_target_fcurves(context)
        modified_curves = 0

        for fc in fcurves:
            selected = [kp for kp in fc.keyframe_points if kp.select_control_point]
            if len(selected) < 2:
                continue

            selected.sort(key=lambda kp: kp.co.x)
            start_frame = selected[0].co.x

            for i, kp in enumerate(selected):
                if i == 0:
                    continue
                new_x = start_frame + self.spacing * i
                if self.snap_to_int:
                    new_x = round(new_x)

                # Shift Bezier handles by the same offset so curve shapes don't distort
                delta_x = new_x - kp.co.x
                kp.co.x = new_x
                kp.handle_left.x += delta_x
                kp.handle_right.x += delta_x

            fc.update()
            modified_curves += 1

        if modified_curves == 0:
            self.report({'WARNING'}, "Select at least 2 keyframes on an unlocked F-Curve.")
            return {'CANCELLED'}

        self.report({'INFO'}, f"Spaced keys by {self.spacing:.2f} frames on {modified_curves} F-Curve(s).")
        return {'FINISHED'}


classes = (
            REMOVE_CORRUPTED_PACKED_FILES_OT_VIZOR,
            RESET_TRANSFORM_OT_VIZOR,
            SELECT_VGROUP_BONES_OT_VIZOR,
            CLEAR_MISSING_CHANNELS_OT_VIZOR,
            MIRROR_WEIGHTS_OT_VIZOR,
            OFFSET_KEYFRAMES_OT_VIZOR,
            COPY_SHAPE_KEYS_OT_VIZOR,
            ADD_SHAPEKEY_FROM_SELECTED_MESH_OT_VIZOR,
            CLEAR_EMMPTY_WEIGHTS_OT_VIZOR,
            FIND_CONCAVE_POLY_OT_VIZOR,
            COPY_NLA_OT_VIZOR,
            SCALE_ANIMATION_OT_VIZOR,
            CLEAN_UP_SCENE_OT_VIZOR,
            ANIM_OT_clean_bone_channels_VIZOR,
            CLAMP_FCURVE_HANDLES_OT_VIZOR,
            ResetIKStretch_OT_VIZOR,
            POSE_OT_MaintainVolumeAnimation_OR_VIZOR,
            POSE_SwapAnimationChannels_OT_VIZOR,
            IMAGE_downscale_all_OT_VIZOR,
            NLA_SetPreviewRangeToStrips_OT_VIZOR,
            ANIM_OT_space_keys_evenly,
            VIZOR_ANIMATION_PT_VIZOR,
        )
        
def register():
    for my_class in classes:
        bpy.utils.register_class(my_class)
        
        
def unregister():
    for my_class in reversed(classes):
        try:
            bpy.utils.unregister_class(my_class)
        except Exception:
            pass
            
if __name__ == '__main__':
    register()