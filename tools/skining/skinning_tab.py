import bpy
from bpy.props import IntProperty, FloatProperty
from mathutils import Vector

######################################################
# Panel

class VIZOR_SKINNING_PT_VIZOR(bpy.types.Panel):
    bl_idname = 'VIZOR_SKINNING_PT_VIZOR'
    bl_label = 'Vizor Skinning Panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Skinning'

    def draw(self, context):
        layout = self.layout
        layout.label(text="Skinning & Weights", icon='MOD_ARMATURE')
        box = layout.box()
        
        row = box.row()
        row.operator(CLEAR_VGROUPS_OT_VIZOR.bl_idname, text="Clear All VGs")
        row.operator(MESH_RemoveNonDeformVGroups_OT_VIZOR.bl_idname, text="Rm Non-Def VGs")
        
        row = box.row()
        row.operator(CLEAR_EMMPTY_WEIGHTS_OT_VIZOR.bl_idname, text="Clear Empty")
        row.operator(MIRROR_WEIGHTS_OT_VIZOR.bl_idname, text="Mirror Weights")

        row = box.row()
        row.operator(SELECT_VGROUP_BONES_OT_VIZOR.bl_idname, text="Sel VG Bones")

        row = box.row()
        row.operator(APPLY_ARMATURE_OT_VIZOR.bl_idname, text="Apply Armature")
        row.operator(OBJECT_OT_surface_deform_setup.bl_idname, text="Surf Deform")

class CLEAR_VGROUPS_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.clear_vertex_groups"
    bl_label = "remove all vertex groups"
    bl_description = "remove all vertex groups"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)
    
    def execute(self, context):
        objects = context.selected_objects
        if objects:
            for obj in objects:
                obj.vertex_groups.clear()
                print(f"removed all vertex groups for object: {obj.name}")
            return {'FINISHED'}
        else:
            print("No objects selected!")
            return {'CANCELLED'}
class MESH_RemoveNonDeformVGroups_OT_VIZOR(bpy.types.Operator):
    """Remove all vertex groups not associated with a deforming bone in the armature(s)"""
    bl_idname = "mesh.remove_non_deform_vgroups"
    bl_label = "Remove Non-Deform Vertex Groups"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if not context.selected_objects:
            return False
        
        # Check if at least one selected mesh has an armature modifier
        for obj in context.selected_objects:
            if obj.type == 'MESH':
                if any(m.type == 'ARMATURE' and m.object for m in obj.modifiers):
                    return True
        return False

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
class APPLY_ARMATURE_OT_VIZOR(bpy.types.Operator):
    bl_idname = "skin.apply_armature_mod"
    bl_label = "apply all armature modifiers"
    bl_description = "apply all armature modifiers"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context):
        return bpy.context.selected_objects and bpy.context.selected_objects[0].type == 'MESH'

    def execute(self, context):
        selected_objects = bpy.context.selected_objects
        problem_objects = []

        for obj in selected_objects:
            if obj.type == 'MESH':  # Only process meshes
                armature_modifiers = [mod for mod in obj.modifiers if mod.type == 'ARMATURE']

                if not armature_modifiers:
                    continue  # Skip if no Armature modifier found

                # Ensure object is in Object Mode before applying modifiers
                if obj.mode != 'OBJECT':
                    bpy.ops.object.mode_set(mode='OBJECT')

                bpy.context.view_layer.objects.active = obj  # Set active object

                for mod in armature_modifiers:
                    # Check if the object has shape keys (prevents applying modifier)
                    if obj.data.shape_keys:
                        problem_objects.append((obj.name, "Has shape keys"))
                        continue

                    try:
                        bpy.ops.object.modifier_apply(modifier=mod.name)
                        print(f"✅ Applied '{mod.name}' on '{obj.name}'.")
                    except RuntimeError:
                        problem_objects.append((obj.name, "Unknown error"))

        # Print objects where the modifier couldn't be applied
        if problem_objects:
            print("\n⚠️ The following objects had issues applying Armature modifiers:")
            for obj_name, reason in problem_objects:
                print(f" - {obj_name}: {reason}")
                return {'CANCELLED'}
        return {'FINISHED'}
class OBJECT_OT_surface_deform_setup(bpy.types.Operator):
    """Add/Update Surface Deform modifier and bind"""
    bl_idname = "object.surface_deform_setup"
    bl_label = "Setup Surface Deform"
    bl_options = {'REGISTER', 'UNDO'}
        
    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH' and len(context.selected_objects) >= 2

    def execute(self, context):
        active = context.active_object
        selected = context.selected_objects

        # Require at least two objects: target and deform mesh
        if len(selected) < 2 or active.type != 'MESH':
            self.report({'ERROR'}, "Select a mesh target and another object to deform.")
            return {'CANCELLED'}

        # Target = active object, Deforming object = first other mesh in selection
        target_obj = active
        deform_objs = (obj for obj in selected if obj != active and obj.type == 'MESH')
        for deform_obj in deform_objs:
            if not deform_obj:
                self.report({'ERROR'}, "No deform mesh found in selection.")
                return {'CANCELLED'}

            # Find or create Surface Deform modifier
            sdef_mod = None
            for mod in deform_obj.modifiers:
                if mod.type == 'SURFACE_DEFORM':
                    sdef_mod = mod
                    break

            if not sdef_mod:
                sdef_mod = deform_obj.modifiers.new(name="SurfaceDeform", type='SURFACE_DEFORM')

            # Move modifier to top of stack
            while deform_obj.modifiers[0] != sdef_mod:
                bpy.context.view_layer.objects.active = deform_obj
                bpy.ops.object.modifier_move_up(modifier=sdef_mod.name)

            # Set target object
            sdef_mod.target = target_obj

            # Make sure deform_obj is active for binding
            bpy.context.view_layer.objects.active = deform_obj

            # Bind or Rebind
            if not sdef_mod.is_bound:
                bpy.ops.object.surfacedeform_bind(modifier=sdef_mod.name)
            else:
                bpy.ops.object.surfacedeform_bind(modifier=sdef_mod.name)
                bpy.ops.object.surfacedeform_bind(modifier=sdef_mod.name)

        self.report({'INFO'}, f"Surface Deform set up on {deform_obj.name} with target {target_obj.name}")
        return {'FINISHED'}


classes = (
    CLEAR_VGROUPS_OT_VIZOR,
    MESH_RemoveNonDeformVGroups_OT_VIZOR,
    CLEAR_EMMPTY_WEIGHTS_OT_VIZOR,
    MIRROR_WEIGHTS_OT_VIZOR,
    SELECT_VGROUP_BONES_OT_VIZOR,
    APPLY_ARMATURE_OT_VIZOR,
    OBJECT_OT_surface_deform_setup,
    VIZOR_SKINNING_PT_VIZOR,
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
            
if __name__ == "__main__":
    register()