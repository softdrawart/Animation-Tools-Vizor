import bpy
import bmesh
from mathutils.kdtree import KDTree


class MIRROR_WEIGHTS_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.mirror_skin_weights"
    bl_label = "mirror all skin weights"
    bl_description = "mirror all skin weights"
    bl_options = {'REGISTER', 'UNDO'}
    
    all: bpy.props.BoolProperty(
        name="All Deform Bones",
        description="If True, mirrors all deformation bones. If False, only selected deformation bones",
        default=False
    )
    
    override: bpy.props.BoolProperty(
        name="Override Existing",
        description="If True, removes existing mirrored weights and replaces them",
        default=False
    )

    empty: bpy.props.BoolProperty(
        name="Keep new vertex groups empty",
        description="If True, keeps new vertex groups empty",
        default=False
    )

    @classmethod
    def poll(cls, context):
        # Ensure the operator only runs in Weight Paint mode with a valid mesh and armature
        if context.mode != 'PAINT_WEIGHT':
            return False
        mesh = context.active_object
        if not mesh or mesh.type != 'MESH':
            return False
        
        armature_obj = mesh.find_armature()
        if not armature_obj:
            return False
        
        return True
    
    def execute(self, context):
        # Get the active object
        obj = context.active_object

        if not obj or obj.type != 'MESH':
            self.report({'WARNING'}, "Selected object is not a mesh. Aborting.")
            return {'CANCELLED'}

        # Find the armature linked to this mesh to check for bone data
        armature_obj = None
        for mod in obj.modifiers:
            if mod.type == 'ARMATURE' and mod.object:
                armature_obj = mod.object
                break
                
        if not armature_obj:
            self.report({'WARNING'}, "No Armature modifier found on the active mesh.")
            return {'CANCELLED'}

        vertex_group_names = [group.name for group in obj.vertex_groups]

        # Loop through the vertex group names
        for old_group_name in vertex_group_names:
            # Check if this vertex group corresponds to a bone in the armature
            bone = armature_obj.pose.bones.get(old_group_name)
            def_bone = armature_obj.data.bones.get(old_group_name)
            if not bone:
                continue
                
            # Must be a deformation bone
            if not def_bone.use_deform:
                continue
                
            # If 'all' is False, only process selected bones
            if not self.all and bone and not bone.select:
                continue

            new_group_name = None
            
            # Check for naming conventions and define the target mirrored name
            if '.L' in old_group_name:
                new_group_name = old_group_name.replace('.L', '.R')
            elif '.R' in old_group_name:
                new_group_name = old_group_name.replace('.R', '.L')
            elif 'Left' in old_group_name:
                new_group_name = old_group_name.replace('Left', 'Right')
            elif 'Right' in old_group_name:
                new_group_name = old_group_name.replace('Right', 'Left')
            else:
                continue
                
            # Check if the target mirrored group already exists
            existing_group = obj.vertex_groups.get(new_group_name)
            if existing_group:
                if self.override:
                    # Remove the existing group so it can be replaced cleanly
                    obj.vertex_groups.remove(existing_group)
                else:
                    # Skip mirroring this group if override is False
                    continue
            
            # Ensure the source group still exists
            if not obj.vertex_groups.get(old_group_name):
                continue
            if self.empty:
                obj.vertex_groups.new(name=new_group_name)
                continue
            # Set the current vertex group as active
            bpy.ops.object.vertex_group_set_active(group=old_group_name)

            # Copy the current vertex group
            bpy.ops.object.vertex_group_copy()

            # Mirror the vertex group using topology
            bpy.ops.object.vertex_group_mirror(use_topology=False)

            # Rename the new mirrored vertex group
            context.active_object.vertex_groups.active.name = new_group_name
            print(f"Weight group {new_group_name} mirrored and duplicated.")
            
        return {'FINISHED'}

class MESH_OT_selected_vertices_bisect_mirror_weights(bpy.types.Operator):
    """Mirror weights automatically to the selected side using a bisected duplicate"""
    bl_idname = "mesh.selected_vertices_bisect_mirror_weights"
    bl_label = "Selected Vertices Bisect Mirror Weights"
    bl_options = {'REGISTER', 'UNDO'}

    mirror_axis: bpy.props.EnumProperty(
        name="Mirror Axis",
        description="Axis to mirror and bisect across",
        items=[
            ('X', "X", "Mirror across X axis"),
            ('Y', "Y", "Mirror across Y axis"),
            ('Z', "Z", "Mirror across Z axis"),
        ],
        default='X'
    )

    selected_bone_only: bpy.props.BoolProperty(
        name="Selected Bone Only",
        description="Transfer only the selected pose bone's weights and preserve other vertex weights",
        default=False
    )

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and context.active_object is not None and context.active_object.type == 'MESH'

    def transfer_selected_bone_weights(self, context, target_obj, source_obj, bone_name):
        source_group = source_obj.vertex_groups.get(bone_name)
        if not source_group:
            self.report({'ERROR'}, f"No source vertex group found for selected bone '{bone_name}'.")
            return False

        target_group = target_obj.vertex_groups.get(bone_name)
        if not target_group:
            target_group = target_obj.vertex_groups.new(name=bone_name)

        bm = bmesh.from_edit_mesh(target_obj.data)
        weight_layer = bm.verts.layers.deform.active
        if not weight_layer:
            weight_layer = bm.verts.layers.deform.new()

        selected_verts = [v for v in bm.verts if v.select]
        if not selected_verts:
            self.report({'WARNING'}, "No target vertices selected!")
            return False

        bm_source = bmesh.new()
        bm_source.from_mesh(source_obj.data)
        source_weight_layer = bm_source.verts.layers.deform.active
        if not source_weight_layer:
            bm_source.free()
            self.report({'ERROR'}, "Mirrored source has no vertex weights.")
            return False

        bm_source.verts.ensure_lookup_table()
        tree = KDTree(len(bm_source.verts))
        for index, vert in enumerate(bm_source.verts):
            tree.insert(source_obj.matrix_world @ vert.co, index)
        tree.balance()

        target_matrix = target_obj.matrix_world
        distance_limit = context.scene.weight_transfer_threshold
        transferred_count = 0

        for vert in selected_verts:
            _, source_index, distance = tree.find(target_matrix @ vert.co)
            if distance > distance_limit:
                continue

            source_weights = bm_source.verts[source_index][source_weight_layer]
            target_weights = vert[weight_layer]
            if source_group.index in source_weights:
                target_weights[target_group.index] = source_weights[source_group.index]
            elif target_group.index in target_weights:
                del target_weights[target_group.index]
            transferred_count += 1

        bm_source.free()
        bmesh.update_edit_mesh(target_obj.data)
        self.report({'INFO'}, f"Transferred selected bone weights to {transferred_count} vertices.")
        return True

    def execute(self, context):
        orig_obj = context.active_object
        scene = context.scene

        selected_bone_name = None
        if self.selected_bone_only:
            selected_bone = context.active_pose_bone
            if selected_bone is None:
                selected_bones = context.selected_pose_bones or []
                if len(selected_bones) == 1:
                    selected_bone = selected_bones[0]

            armature_objects = [
                modifier.object
                for modifier in orig_obj.modifiers
                if modifier.type == 'ARMATURE' and modifier.object
            ]
            if selected_bone is None:
                selected_bones = [
                    bone
                    for armature_obj in armature_objects
                    for bone in armature_obj.pose.bones
                    if bone.select
                ]
                if len(selected_bones) == 1:
                    selected_bone = selected_bones[0]

            if selected_bone is None:
                active_group = orig_obj.vertex_groups.active
                if active_group and any(
                    armature_obj.pose.bones.get(active_group.name)
                    for armature_obj in armature_objects
                ):
                    selected_bone_name = active_group.name

            if selected_bone is not None:
                selected_bone_name = selected_bone.name

            if selected_bone_name is None:
                self.report({'ERROR'}, "Select an active pose bone or its matching active vertex group.")
                return {'CANCELLED'}

        # 1. Evaluate vertex selection sides using bmesh
        bm = bmesh.from_edit_mesh(orig_obj.data)
        
        axis_index = {'X': 0, 'Y': 1, 'Z': 2}[self.mirror_axis]
        has_positive = False
        has_negative = False
        
        selected_verts = [v for v in bm.verts if v.select]
        if not selected_verts:
            self.report({'ERROR'}, "No vertices selected.")
            return {'CANCELLED'}

        for v in selected_verts:
            val = v.co[axis_index]
            if val > 0.0001:
                has_positive = True
            elif val < -0.0001:
                has_negative = True

        if has_positive and has_negative:
            self.report({'ERROR'}, "Both sides selected! Please select vertices on only one side of the axis.")
            return {'CANCELLED'}
        
        if not has_positive and not has_negative:
            self.report({'ERROR'}, "Selected vertices are perfectly centered on the mirror axis.")
            return {'CANCELLED'}

        # Blender mirrors + to - by default. 
        # If selection is positive, we need to copy from negative, so we must flip the bisect.
        auto_flip = has_positive 

        prev_source_obj = scene.weight_source_object
        dup_obj = None

        try:
            # 2. Switch to Object Mode to safely duplicate
            bpy.ops.object.mode_set(mode='OBJECT')

            # 3. Duplicate the active mesh object
            bpy.ops.object.select_all(action='DESELECT')
            orig_obj.select_set(True)
            context.view_layer.objects.active = orig_obj
            
            bpy.ops.object.duplicate(linked=False)
            dup_obj = context.active_object
            dup_obj.name = orig_obj.name + "_Bisect_Temp"

            # 4. Add and configure the Mirror modifier
            mod = dup_obj.modifiers.new(name="WeightBisectMirror", type='MIRROR')
            
            mod.use_axis[0] = (self.mirror_axis == 'X')
            mod.use_axis[1] = (self.mirror_axis == 'Y')
            mod.use_axis[2] = (self.mirror_axis == 'Z')
            
            mod.use_bisect_axis[0] = (self.mirror_axis == 'X')
            mod.use_bisect_axis[1] = (self.mirror_axis == 'Y')
            mod.use_bisect_axis[2] = (self.mirror_axis == 'Z')
            
            mod.use_bisect_flip_axis[0] = (self.mirror_axis == 'X' and auto_flip)
            mod.use_bisect_flip_axis[1] = (self.mirror_axis == 'Y' and auto_flip)
            mod.use_bisect_flip_axis[2] = (self.mirror_axis == 'Z' and auto_flip)
            
            if self.selected_bone_only:
                mod.use_mirror_vertex_groups = False

            mod.use_clip = True

            # 5. Apply the Mirror modifier
            bpy.ops.object.modifier_apply(modifier=mod.name)

            # 6. Setup for the Proximity Weight Transfer
            scene.weight_source_object = dup_obj

            bpy.ops.object.select_all(action='DESELECT')
            orig_obj.select_set(True)
            context.view_layer.objects.active = orig_obj
            bpy.ops.object.mode_set(mode='EDIT')

            # 7. Transfer all weights, or only the selected bone's influence.
            if self.selected_bone_only:
                if not self.transfer_selected_bone_weights(context, orig_obj, dup_obj, selected_bone_name):
                    return {'CANCELLED'}
            else:
                try:
                    bpy.ops.mesh.proximity_weight_transfer()
                except Exception as e:
                    self.report({'ERROR'}, f"Weight transfer failed: {str(e)}")

            self.report({'INFO'}, f"Weights mirrored automatically (Flip required: {auto_flip}).")
            return {'FINISHED'}
        finally:
            scene.weight_source_object = prev_source_obj

            if context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')

            if dup_obj is not None and dup_obj.name in bpy.data.objects:
                bpy.ops.object.select_all(action='DESELECT')
                dup_obj.select_set(True)
                context.view_layer.objects.active = dup_obj
                bpy.ops.object.delete()

            bpy.ops.object.select_all(action='DESELECT')
            orig_obj.select_set(True)
            context.view_layer.objects.active = orig_obj
            bpy.ops.object.mode_set(mode='EDIT')

class MESH_RemoveNonDeformVGroups_OT_VIZOR(bpy.types.Operator):
    """Remove all vertex groups not associated with a deforming bone in the armature(s)"""
    bl_idname = "mesh.remove_non_deform_vgroups"
    bl_label = "Remove Non-Deform Vertex Groups"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(obj.type == 'MESH' for obj in context.selected_objects)

    def execute(self, context):
        # Filter selection to meshes only
        selected_meshes = [obj for obj in context.selected_objects if obj.type == 'MESH']
        
        total_removed_count = 0
        processed_objects_count = 0

        for obj in selected_meshes:
            # 1. Find all armature modifiers for THIS specific object
            arm_modifiers = [m for m in obj.modifiers if m.type == 'ARMATURE' and m.object]
            
            # Skip this object if it has no armatures assigned
            if not arm_modifiers:
                continue
                
            # 2. Build a set of all valid deform bone names from all attached armatures
            deform_bone_names = set()
            for mod in arm_modifiers:
                arm_obj = mod.object
                for bone in arm_obj.data.bones:
                    if bone.use_deform:
                        deform_bone_names.add(bone.name)

            # 3. Identify vertex groups on this mesh that are NOT in the deform set
            vgroups_to_remove = [vg for vg in obj.vertex_groups if vg.name not in deform_bone_names]

            # 4. Remove the groups
            if vgroups_to_remove:
                processed_objects_count += 1
                for vg in vgroups_to_remove:
                    obj.vertex_groups.remove(vg)
                    total_removed_count += 1
            
        # Final report
        self.report(
            {'INFO'}, 
            f"Processed {processed_objects_count} objects. Removed {total_removed_count} vertex groups."
        )
        
        return {'FINISHED'}
class CLEAR_EMPTY_WEIGHTS_OT_VIZOR(bpy.types.Operator):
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
                if (maxWeight.get(gn) is None or w > maxWeight[gn]):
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

    def execute(self, context):
        obj = context.active_object
        for obj in [obj for obj in context.selected_objects if obj.type=='MESH']:
            self.remove_empty_weights(obj)
        return {'FINISHED'}
class MESH_OT_rename_vg_to_bone_VIZOR(bpy.types.Operator):
    """Rename Active Vertex Group to Active Pose Bone Name"""
    bl_idname = "mesh.rename_vg_to_bone"
    bl_label = "Rename VG to Pose Bone"
    bl_options = {'REGISTER', 'UNDO'}

    mirror_bone_name: bpy.props.BoolProperty(
        name="Mirror Bone Name",
        description="If true, finds and renames the opposite side's vertex group as well",
        default=True
    )

    @classmethod
    def poll(cls, context):
        # 1. Check if the active object is a mesh and has an active vertex group
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            return False
        if not obj.vertex_groups or not obj.vertex_groups.active:
            return False
            
        # 2. Check if an armature is currently selected
        if not any(o.type == 'ARMATURE' for o in context.selected_objects):
            return False
            
        # 3. Check for exactly ONE active and selected pose bone
        if not context.active_pose_bone:
            return False
        if len(context.selected_pose_bones) != 1:
            return False
            
        return True

    def get_side_and_mirror(self, name):
        """Helper to get the side and the expected mirrored string"""
        if name.endswith('.L'): return 'L', name[:-2] + '.R'
        if name.endswith('.R'): return 'R', name[:-2] + '.L'
        if name.endswith('_L'): return 'L', name[:-2] + '_R'
        if name.endswith('_R'): return 'R', name[:-2] + '_L'
        return None, None

    def execute(self, context):
        obj = context.active_object
        active_vg = obj.vertex_groups.active
        active_bone = context.active_pose_bone
        
        # Determine suffixes and mirror names
        vg_side, vg_mirror_name = self.get_side_and_mirror(active_vg.name)
        bone_side, bone_mirror_name = self.get_side_and_mirror(active_bone.name)
        
        # Check condition: if both have sides but they do not match
        if (vg_side and bone_side) and (vg_side != bone_side):
            self.report({'ERROR'}, "Not same side")
            return {'CANCELLED'}
            
        # Rename the active vertex group
        active_vg.name = active_bone.name
        
        # If enabled and both elements are sided, find and rename the mirror group
        if self.mirror_bone_name and vg_mirror_name and bone_mirror_name:
            mirror_vg = obj.vertex_groups.get(vg_mirror_name)
            if mirror_vg:
                mirror_vg.name = bone_mirror_name
                
        return {'FINISHED'}


def swap_vertex_group_names(obj, name1, name2):
    """
    Swaps two vertex group names on an object, or simply renames if only one exists.
    Returns a tuple of booleans indicating which groups were found: (found_name1, found_name2)
    """
    vg1 = obj.vertex_groups.get(name1)
    vg2 = obj.vertex_groups.get(name2)

    if vg1 and vg2:
        # Both exist: swap them safely using a temporary name
        temp_name = f"__SWAP_TEMP_{name1}__"
        while obj.vertex_groups.get(temp_name):
            temp_name += "_"
        vg1.name = temp_name
        vg2.name = name1
        vg1.name = name2
        return True, True
    elif vg1:
        # Only the first exists: rename it to the second
        vg1.name = name2
        return True, False
    elif vg2:
        # Only the second exists: rename it to the first
        vg2.name = name1
        return False, True
    
    # Neither exists
    return False, False


class MESH_OT_swap_bone_weight_names_VIZOR(bpy.types.Operator):
    """Swap vertex group names corresponding to two selected pose bones"""
    bl_idname = "mesh.swap_bone_weight_names"
    bl_label = "Swap Bone Weight Names"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        if not obj or obj.type != 'MESH' or not obj.vertex_groups:
            return False
        selected_bones = context.selected_pose_bones or []
        return len(selected_bones) == 2

    def execute(self, context):
        obj = context.active_object
        bone1, bone2 = context.selected_pose_bones[:2]

        if bone1.name == bone2.name:
            self.report({'WARNING'}, "Selected bones have the same name.")
            return {'CANCELLED'}

        found1, found2 = swap_vertex_group_names(obj, bone1.name, bone2.name)

        if found1 and found2:
            self.report({'INFO'}, f"Swapped vertex groups '{bone1.name}' and '{bone2.name}'.")
        elif found1:
            self.report({'INFO'}, f"Renamed vertex group '{bone1.name}' to '{bone2.name}'.")
        elif found2:
            self.report({'INFO'}, f"Renamed vertex group '{bone2.name}' to '{bone1.name}'.")
        else:
            self.report({'WARNING'}, f"Neither '{bone1.name}' nor '{bone2.name}' has a vertex group on '{obj.name}'.")
            return {'CANCELLED'}

        return {'FINISHED'}


class MESH_OT_switch_bone_weights_sides_VIZOR(bpy.types.Operator):
    """Switch vertex group side suffixes (.L to .R / .R to .L) or swap them if both exist"""
    bl_idname = "mesh.switch_bone_weights_sides"
    bl_label = "Switch Bone Weights Sides"
    bl_options = {'REGISTER', 'UNDO'}

    direction: bpy.props.EnumProperty(
        name="Direction",
        description="Which side suffixes to switch",
        items=[
            ('BOTH', "Both (.L <-> .R)", "Switch .L to .R and .R to .L"),
            ('L_TO_R', ".L to .R", "Find .L and change it to .R"),
            ('R_TO_L', ".R to .L", "Find .R and change it to .L"),
        ],
        default='BOTH'
    )

    selected_bones_only: bpy.props.BoolProperty(
        name="Selected Bones Only",
        description="Only affect vertex groups matching selected pose bones (swaps with mirror even if mirror isn't selected)",
        default=True
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == 'MESH' and len(obj.vertex_groups) > 0

    def execute(self, context):
        obj = context.active_object
        selected_bone_names = {b.name for b in (context.selected_pose_bones or [])}

        if self.selected_bones_only and not selected_bone_names:
            self.report({'WARNING'}, "No pose bones selected.")
            return {'CANCELLED'}

        processed_names = set()
        swapped_count = 0
        renamed_count = 0

        # Snapshot the list to safely iterate while changing names
        vertex_groups = list(obj.vertex_groups)

        for vg in vertex_groups:
            if vg.name in processed_names:
                continue

            if self.selected_bones_only and vg.name not in selected_bone_names:
                continue

            target_name = None
            if self.direction in {'BOTH', 'L_TO_R'} and '.L' in vg.name:
                target_name = vg.name.replace('.L', '.R')
            elif self.direction in {'BOTH', 'R_TO_L'} and '.R' in vg.name:
                target_name = vg.name.replace('.R', '.L')

            if target_name and target_name != vg.name:
                original_name = vg.name
                
                # Execute the swap/rename utility
                found_orig, found_target = swap_vertex_group_names(obj, original_name, target_name)
                
                if found_orig and found_target:
                    swapped_count += 1
                elif found_orig or found_target:
                    renamed_count += 1
                    
                processed_names.add(original_name)
                processed_names.add(target_name)

        if swapped_count == 0 and renamed_count == 0:
            self.report({'INFO'}, "No matching vertex groups found to switch/swap.")
            return {'CANCELLED'}

        self.report({'INFO'}, f"Swapped {swapped_count} pair(s) and renamed {renamed_count} group(s).")
        return {'FINISHED'}
class VIEW3D_PT_other_tools(bpy.types.Panel):
    """Creates a Panel in the 3D Viewport UI sidebar"""
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Skinning'
    bl_label = "Skin Weights Tools"

    def draw(self, context):
        layout = self.layout
        
        # --- NATIVE VERTEX WEIGHTS PANEL ---
        layout.label(text="Vertex Weights:")
        row = layout.row()
        row.operator("object.vertex_weight_normalize_active_vertex", text="Normalize")
        row.operator("object.vertex_weight_copy", text="Copy")
        layout.separator()

        # --- CUSTOM TOOLS ---
        layout.label(text="Custom Tools:")
        layout.operator("mesh.rename_vg_to_bone", text="Rename VG to Bone", icon='MOD_MIRROR')
        layout.operator("mesh.swap_bone_weight_names", text="Swap Bone Weight Names", icon='ARROW_LEFTRIGHT')
        layout.operator("mesh.switch_bone_weights_sides", text="Switch Bone Weights Sides", icon='FILE_REFRESH')
        layout.operator("animation.mirror_skin_weights", text="Mirror Skin Weights", icon='MOD_MIRROR')
        layout.operator("mesh.selected_vertices_bisect_mirror_weights", text="Bisect Mirror Weights", icon='MOD_MIRROR')
        layout.operator("mesh.remove_non_deform_vgroups", text="Remove Non-Deform Vertex Groups", icon='X')
        layout.operator("skin.clear_empty_weights", text="Clear Empty Weights", icon='X')

# List of classes to register
classes = (
    MIRROR_WEIGHTS_OT_VIZOR,
    CLEAR_EMPTY_WEIGHTS_OT_VIZOR,
    VIEW3D_PT_other_tools,
    MESH_RemoveNonDeformVGroups_OT_VIZOR,
    MESH_OT_selected_vertices_bisect_mirror_weights,
    MESH_OT_rename_vg_to_bone_VIZOR,
    MESH_OT_swap_bone_weight_names_VIZOR,
    MESH_OT_switch_bone_weights_sides_VIZOR,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass

if __name__ == "__main__":
    register()