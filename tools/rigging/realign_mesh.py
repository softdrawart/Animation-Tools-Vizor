import bpy
import json
from bpy.props import PointerProperty, BoolProperty, StringProperty
from bpy.types import PropertyGroup, Operator, Panel
from bpy.app.handlers import persistent

PROXY_SUFFIX = "_SD_Proxy"
ROLL_OFFSET = 0.05
CENTER_EPSILON = 1e-4  # Threshold for treating a bone as centered on X=0

# Guards against infinite loops and unsafe mode-switching inside depsgraph handlers
_is_realigning = False
_timer_pending = False


# -------------------------------------------------------------------------
# Core Functions
# -------------------------------------------------------------------------

def realign_metarig_from_proxy(context):
    """Reads the evaluated proxy mesh and updates the metarig's Edit Bones."""
    global _is_realigning
    if _is_realigning:
        return False

    props = context.scene.metarig_deform
    arm_obj = props.metarig_obj
    proxy_obj = bpy.data.objects.get(props.proxy_name)

    if not arm_obj or not proxy_obj or "bone_map" not in proxy_obj:
        return False

    _is_realigning = True
    try:
        bone_map = json.loads(proxy_obj["bone_map"])

        # Evaluate deformed proxy mesh
        depsgraph = context.evaluated_depsgraph_get()
        eval_proxy = proxy_obj.evaluated_get(depsgraph)
        eval_mesh = eval_proxy.to_mesh()

        proxy_mat = eval_proxy.matrix_world
        arm_mat_inv = arm_obj.matrix_world.inverted()

        new_transforms = {}
        for bone_name, data in bone_map.items():
            # Never move root bones
            if "root" in bone_name.lower():
                continue
            if isinstance(data, dict):
                h_idx, t_idx, z_idx = data["verts"]
                is_center = data["is_center"]
                orig_roll = data["orig_roll"]
            else:
                h_idx, t_idx, z_idx = data
                is_center = False
                orig_roll = 0.0

            head_l = arm_mat_inv @ (proxy_mat @ eval_mesh.vertices[h_idx].co)
            tail_l = arm_mat_inv @ (proxy_mat @ eval_mesh.vertices[t_idx].co)
            z_pt_l = arm_mat_inv @ (proxy_mat @ eval_mesh.vertices[z_idx].co)
            z_vec = (z_pt_l - head_l).normalized()

            # Keep center-plane bones strictly on X = 0
            if is_center:
                head_l.x = 0.0
                tail_l.x = 0.0

            new_transforms[bone_name] = (head_l, tail_l, z_vec, is_center, orig_roll)

        eval_proxy.to_mesh_clear()

        # Save current selection and active object
        prev_active = context.view_layer.objects.active
        prev_selected = [obj for obj in context.selected_objects]
        prev_mode = prev_active.mode if prev_active else 'OBJECT'

        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        # Switch to Armature Edit Mode and apply transforms
        bpy.ops.object.select_all(action='DESELECT')
        arm_obj.select_set(True)
        context.view_layer.objects.active = arm_obj
        bpy.ops.object.mode_set(mode='EDIT')

        for bone_name, (head_l, tail_l, z_vec, is_center, orig_roll) in new_transforms.items():
            ebone = arm_obj.data.edit_bones.get(bone_name)
            if ebone:
                ebone.head = head_l
                ebone.tail = tail_l
                if is_center:
                    ebone.roll = orig_roll
                elif z_vec.length > 0.0:
                    ebone.align_roll(z_vec)

        bpy.ops.object.mode_set(mode='OBJECT')

        # Restore previous selection and mode
        bpy.ops.object.select_all(action='DESELECT')
        for obj in prev_selected:
            if obj and obj.name in bpy.data.objects:
                obj.select_set(True)
        if prev_active and prev_active.name in bpy.data.objects:
            context.view_layer.objects.active = prev_active
            if prev_mode != 'OBJECT':
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except RuntimeError:
                    pass

        return True
    finally:
        _is_realigning = False


def _deferred_realign():
    """Runs realign safely outside of the depsgraph_update_post callback."""
    global _timer_pending
    _timer_pending = False

    context = bpy.context
    if not context or not context.scene:
        return None

    # Only auto-realign in Object Mode to avoid interrupting Sculpt/Edit strokes
    if context.mode == 'OBJECT':
        realign_metarig_from_proxy(context)
    return None


@persistent
def depsgraph_update_handler(scene, depsgraph):
    """Triggers deferred realignment whenever the source mesh updates."""
    global _timer_pending
    if _is_realigning or _timer_pending:
        return

    props = getattr(scene, "metarig_deform", None)
    if not props or not props.auto_realign or not props.source_mesh:
        return

    source_obj = props.source_mesh
    for update in depsgraph.updates:
        if update.id.original == source_obj and (
            update.is_updated_geometry or update.is_updated_transform
        ):
            _timer_pending = True
            bpy.app.timers.register(_deferred_realign, first_interval=0.05)
            break


# -------------------------------------------------------------------------
# Properties
# -------------------------------------------------------------------------

def poll_mesh(self, obj):
    return obj.type == 'MESH'


def poll_armature(self, obj):
    return obj.type == 'ARMATURE'


class METARIG_DEFORM_Properties(PropertyGroup):
    source_mesh: PointerProperty(
        name="Source Mesh",
        description="The mesh you will deform/reshape",
        type=bpy.types.Object,
        poll=poll_mesh,
    )
    metarig_obj: PointerProperty(
        name="Metarig",
        description="The Rigify metarig or Armature to realign",
        type=bpy.types.Object,
        poll=poll_armature,
    )
    auto_realign: BoolProperty(
        name="Auto-Realign",
        description="Automatically realign bones when the source mesh updates in Object Mode (e.g., Shape Keys, Lattices, Modifiers)",
        default=False,
    )
    proxy_name: StringProperty(
        name="Proxy Name",
        default="",
    )
    realign_on_finalize: BoolProperty(
        name="Realign Bones",
        description="Realign metarig bones one final time before deleting the proxy",
        default=True,
    )


# -------------------------------------------------------------------------
# Operators
# -------------------------------------------------------------------------

class METARIG_OT_create_bind_proxy(Operator):
    bl_idname = "metarig_deform.create_bind_proxy"
    bl_label = "Create & Bind Proxy"
    bl_description = "Generate a triangle-per-bone proxy mesh and bind it to the Source Mesh via Surface Deform"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props = context.scene.metarig_deform
        arm_obj = props.metarig_obj
        target_obj = props.source_mesh

        if not arm_obj or not target_obj:
            self.report({'ERROR'}, "Select both a Source Mesh and a Metarig first.")
            return {'CANCELLED'}

        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        proxy_name = f"{arm_obj.name}{PROXY_SUFFIX}"
        props.proxy_name = proxy_name

        # Remove old proxy if it exists
        old_proxy = bpy.data.objects.get(proxy_name)
        if old_proxy:
            old_mesh = old_proxy.data
            bpy.data.objects.remove(old_proxy, do_unlink=True)
            if old_mesh and old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)

        # Extract bone heads, tails, and Z-axis points in World Space
        bpy.ops.object.select_all(action='DESELECT')
        arm_obj.select_set(True)
        context.view_layer.objects.active = arm_obj
        bpy.ops.object.mode_set(mode='EDIT')

        verts = []
        faces = []
        bone_map = {}
        mat_world = arm_obj.matrix_world

        for ebone in arm_obj.data.edit_bones:
            # Skip root bones completely
            if "root" in ebone.name.lower():
                continue

            idx = len(verts)
            head_w = mat_world @ ebone.head
            tail_w = mat_world @ ebone.tail
            z_pt_w = mat_world @ (ebone.head + ebone.z_axis * ROLL_OFFSET)

            is_center = (
                abs(ebone.head.x) < CENTER_EPSILON
                and abs(ebone.tail.x) < CENTER_EPSILON
            )

            verts.extend([head_w, tail_w, z_pt_w])
            faces.append((idx, idx + 1, idx + 2))
            bone_map[ebone.name] = {
                "verts": [idx, idx + 1, idx + 2],
                "is_center": is_center,
                "orig_roll": float(ebone.roll),
            }

        bpy.ops.object.mode_set(mode='OBJECT')

        # Create proxy mesh object
        mesh = bpy.data.meshes.new(proxy_name)
        mesh.from_pydata(verts, [], faces)
        mesh.update()

        proxy_obj = bpy.data.objects.new(proxy_name, mesh)
        context.collection.objects.link(proxy_obj)
        proxy_obj.display_type = 'WIRE'
        proxy_obj.hide_render = True
        proxy_obj["bone_map"] = json.dumps(bone_map)

        # Add and bind Surface Deform modifier
        mod = proxy_obj.modifiers.new(name="SurfaceDeform", type='SURFACE_DEFORM')
        mod.target = target_obj

        bpy.ops.object.select_all(action='DESELECT')
        proxy_obj.select_set(True)
        context.view_layer.objects.active = proxy_obj
        bpy.ops.object.surfacedeform_bind(modifier=mod.name)

        # Reselect Source Mesh so the user can start deforming immediately
        bpy.ops.object.select_all(action='DESELECT')
        target_obj.select_set(True)
        context.view_layer.objects.active = target_obj

        self.report({'INFO'}, f"Bound proxy '{proxy_name}' to '{target_obj.name}'.")
        return {'FINISHED'}


class METARIG_OT_realign_bones(Operator):
    bl_idname = "metarig_deform.realign_bones"
    bl_label = "Realign Metarig"
    bl_description = "Snap the metarig's Edit Bones (head, tail, roll) to the current deformed proxy"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if realign_metarig_from_proxy(context):
            self.report({'INFO'}, "Metarig realigned to deformed mesh.")
            return {'FINISHED'}
        self.report({'ERROR'}, "No bound proxy found. Run Stage 1 first.")
        return {'CANCELLED'}


class METARIG_OT_finalize(Operator):
    bl_idname = "metarig_deform.finalize"
    bl_label = "Finalize & Clean Up"
    bl_description = "Perform final realignment, disable Auto-Realign, and delete the temporary proxy mesh"
    bl_options = {'REGISTER', 'UNDO'}
    realign_bones: BoolProperty(
        name="Realign Bones",
        description="Realign metarig bones before cleaning up",
        default=True,
    )

    def execute(self, context):
        props = context.scene.metarig_deform
        props.auto_realign = False

        # Final bone alignment before cleanup
        if self.realign_bones:
            realign_metarig_from_proxy(context)

        # Remove temporary proxy object and its mesh data-block
        proxy_obj = bpy.data.objects.get(props.proxy_name)
        if proxy_obj:
            proxy_mesh = proxy_obj.data
            bpy.data.objects.remove(proxy_obj, do_unlink=True)
            if proxy_mesh and proxy_mesh.users == 0:
                bpy.data.meshes.remove(proxy_mesh)

        props.proxy_name = ""
        self.report({'INFO'}, "Metarig finalized and temporary proxy removed.")
        return {'FINISHED'}


# -------------------------------------------------------------------------
# UI Panel
# -------------------------------------------------------------------------

class VIEW3D_PT_metarig_surface_deform(Panel):
    bl_label = "Metarig Surface Deform"
    bl_idname = "VIEW3D_PT_metarig_surface_deform"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Rigging"

    def draw(self, context):
        layout = self.layout
        props = context.scene.metarig_deform
        proxy_exists = bool(props.proxy_name and props.proxy_name in bpy.data.objects)

        # Stage 1: Setup & Bind
        box1 = layout.box()
        box1.label(text="Stage 1: Setup & Bind", icon='OUTLINER_OB_ARMATURE')
        box1.prop(props, "source_mesh")
        box1.prop(props, "metarig_obj")
        row = box1.row()
        row.enabled = bool(props.source_mesh and props.metarig_obj)
        row.operator("metarig_deform.create_bind_proxy", icon='MOD_MESHDEFORM')

        # Stage 2: Deform & Realign
        box2 = layout.box()
        box2.label(text="Stage 2: Deform & Realign", icon='POSE_HLT')
        col = box2.column(align=True)
        col.enabled = proxy_exists
        col.operator("metarig_deform.realign_bones", icon='FILE_REFRESH')
        col.prop(props, "auto_realign", toggle=True, icon='AUTO')

        # Stage 3: Finalize
        box3 = layout.box()
        box3.label(text="Stage 3: Finalize", icon='CHECKMARK')
        col = box3.column(align=True)
        col.enabled = proxy_exists
        col.prop(props, "realign_on_finalize")
        op = col.operator("metarig_deform.finalize", icon='TRASH')
        op.realign_bones = props.realign_on_finalize


# -------------------------------------------------------------------------
# Registration
# -------------------------------------------------------------------------

classes = (
    METARIG_DEFORM_Properties,
    METARIG_OT_create_bind_proxy,
    METARIG_OT_realign_bones,
    METARIG_OT_finalize,
    VIEW3D_PT_metarig_surface_deform,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.metarig_deform = PointerProperty(type=METARIG_DEFORM_Properties)
    if depsgraph_update_handler not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(depsgraph_update_handler)


def unregister():
    if depsgraph_update_handler in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(depsgraph_update_handler)
    if hasattr(bpy.types.Scene, "metarig_deform"):
        del bpy.types.Scene.metarig_deform
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()