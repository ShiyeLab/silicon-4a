"""Render an editable Cycles product study or an imported glTF model in Blender."""

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--model", type=Path, help="GLB or glTF with its textures")
    p.add_argument("--screen", type=Path, help="Image or movie for a UV-mapped mesh")
    p.add_argument("--mesh", default="Screen")
    p.add_argument("--flip-v", action="store_true")
    p.add_argument("--hdri", type=Path)
    p.add_argument("--transparent", action="store_true")
    p.add_argument("--save", action="store_true", help="Keep an editable studio.blend")
    p.add_argument("--width", type=int, default=960)
    p.add_argument("--height", type=int, default=540)
    p.add_argument("--frames", type=int, default=72)
    p.add_argument("--fps", type=int, default=24)
    p.add_argument("--frame", type=int, help="Render one zero-based frame on the same timeline")
    p.add_argument("--samples", type=int, default=16)
    p.add_argument("--device", default="CPU", choices=["CPU", "METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"])
    if "--" not in sys.argv:
        p.error("Pass script arguments after --")
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if min(args.frames, args.samples, args.fps) < 1 or min(args.width, args.height) < 4:
        p.error("Invalid render size, samples or timing")
    if args.frame is not None and not 0 <= args.frame < args.frames:
        p.error("Expected 0 <= frame < frames")
    if args.screen and not args.model:
        p.error("--screen requires --model")
    for path in (args.model, args.screen, args.hdri):
        if path and not path.is_file():
            p.error(f"Missing input: {path.name}")
    return args


def material(name, rgb, metal, rough):
    mat = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*rgb, 1)
    shader.inputs["Metallic"].default_value = metal
    shader.inputs["Roughness"].default_value = rough
    return mat, shader


def screen_texture(obj, args):
    if obj is None or obj.type != "MESH" or not obj.data.uv_layers:
        raise ValueError("Select a separate screen mesh with UVs using --mesh")
    mat, surface = material("Display glass", (.012, .015, .021), 0, .16)
    surface.inputs["Coat Weight"].default_value = .2
    surface.inputs["Coat Roughness"].default_value = .08
    surface.inputs["Specular IOR Level"].default_value = .15
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    screen = nodes.new("ShaderNodeTexImage")
    screen.image = bpy.data.images.load(str(args.screen.resolve()))
    if screen.image.source == "MOVIE":
        screen.image_user.frame_duration = screen.image.frame_duration
        screen.image_user.frame_start = 1
        screen.image_user.use_auto_refresh = True
    uv = nodes.new("ShaderNodeTexCoord").outputs["UV"]
    if args.flip_v:
        flip = nodes.new("ShaderNodeMapping")
        flip.inputs["Scale"].default_value[1] = -1
        flip.inputs["Location"].default_value[1] = 1
        link(uv, flip.inputs["Vector"])
        uv = flip.outputs["Vector"]
    link(uv, screen.inputs["Vector"])
    link(screen.outputs["Color"], surface.inputs["Emission Color"])
    surface.inputs["Emission Strength"].default_value = 1.1
    obj.data = obj.data.copy()
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def product(args):
    bpy.ops.import_scene.gltf(filepath=str(args.model.resolve()))
    bpy.context.view_layer.update()
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    points = [obj.matrix_world @ Vector(p) for obj in meshes for p in obj.bound_box]
    if not points:
        raise ValueError("No product mesh")
    lo, hi = (Vector([fn(axis) for axis in zip(*points)]) for fn in (min, max))
    # Normalize the whole hierarchy once. Keep local pivots, skinning and UVs.
    scale = 2 / (hi - lo).length
    roots = [o for o in bpy.context.scene.objects if not o.parent]
    rig = bpy.data.objects.new("Product", None)
    bpy.context.scene.collection.objects.link(rig)
    for obj in roots:
        obj.parent = rig
    rig.scale = (scale,) * 3
    rig.location = -(lo + hi) * (scale / 2)
    if args.screen:
        screen_texture(bpy.data.objects.get(args.mesh), args)
    return lo.z * scale + rig.location.z


def study():
    colors = [(.022, .17, .24), (.89, .42, .12), (.068, .37, .42)]
    rings = []
    for i, color in enumerate(colors):
        bpy.ops.mesh.primitive_torus_add(major_radius=.93 - i*.213, minor_radius=.067,
                                        major_segments=128, minor_segments=32)
        bpy.ops.object.shade_smooth()
        ring = bpy.context.object
        ring.data.materials.append(material("Enamel", color, .68, .21)[0])
        rings.append(ring)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=.295)
    bpy.ops.object.shade_smooth()
    bpy.context.object.data.materials.append(material("Porcelain", (.95, .72, .44), .1, .18)[0])
    return rings


def lighting(scene, hdri):
    scene.world = bpy.data.worlds.new("Ambient")
    if bpy.app.version < (5, 0, 0):
        scene.world.use_nodes = True
    graph = scene.world.node_tree
    bg = graph.nodes.get("Background")
    bg.inputs["Color"].default_value = (.08, .12, .18, 1)
    if hdri:
        env = graph.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(str(hdri.resolve()))
        graph.links.new(env.outputs["Color"], bg.inputs["Color"])
        bg.inputs["Strength"].default_value = .48
    for pos, w, h, power, color in [
        ((-3, -3, 4), 4, 2, 530, (1, .91, .8)),
        ((2, 2, 2), .55, 4, 650, (.65, .86, 1)),
        ((3, -2, .5), 1, 3, 175, (1, .76, .54)),
    ]:
        bpy.ops.object.light_add(type="AREA", location=pos)
        light = bpy.context.object
        light.rotation_euler = (-light.location).to_track_quat("-Z", "Y").to_euler()
        light.data.shape = "RECTANGLE"
        light.data.size, light.data.size_y = w, h
        light.data.energy, light.data.color = power, color


def main():
    args = arguments()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    r = scene.render
    r.engine = "CYCLES"
    if args.device != "CPU":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = args.device
        prefs.get_devices()
        for dev in prefs.devices:
            dev.use = dev.type == args.device
        if not any(d.use for d in prefs.devices):
            raise RuntimeError("Requested GPU unavailable. Omit --device for CPU.")
        scene.cycles.device = "GPU"
    else:
        scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True
    scene.view_settings.view_transform = "AgX"
    r.resolution_x, r.resolution_y, r.resolution_percentage = args.width, args.height, 100
    r.image_settings.file_format = "PNG"
    r.film_transparent = args.transparent
    r.image_settings.color_mode = "RGBA" if args.transparent else "RGB"
    r.fps = args.fps
    scene.frame_start, scene.frame_end = 1, args.frames
    rings = [] if args.model else study()
    floor = product(args) if args.model else -1.08
    if not args.transparent:
        # Sweep the floor into the back wall so a moving camera never sees a horizon seam.
        profile = [(-8, floor)]
        for i in range(33):
            a = math.pi * i / 64
            profile.append((2 + 2 * math.sin(a), floor + 2 * (1 - math.cos(a))))
        profile.append((4, 10))
        mesh = bpy.data.meshes.new("Sweep")
        verts = [(x, y, z) for y, z in profile for x in (-15, 15)]
        mesh.from_pydata(verts, [], [(i, i+1, i+3, i+2) for i in range(0, len(verts)-2, 2)])
        for face in mesh.polygons:
            face.use_smooth = True
        mesh.materials.append(material("Slate", (.022, .046, .08), .24, .32)[0])
        scene.collection.objects.link(bpy.data.objects.new("Sweep", mesh))
    lighting(scene, args.hdri)
    bpy.ops.object.camera_add()
    camera = scene.camera = bpy.context.object
    camera.data.lens = 52
    camera.data.sensor_fit = "VERTICAL" if args.width >= args.height else "HORIZONTAL"
    camera.data.sensor_width = camera.data.sensor_height = 32
    # Key all frames, even for a single-frame preview or a partial rebuild.
    for i in range(args.frames):
        t = i / max(1, args.frames - 1)
        ease = t * t * (3 - 2 * t)
        angle = -.58 + .86 * ease
        distance = 4.9 - .72 * ease
        camera.location = (distance * math.sin(angle), -distance * math.cos(angle), 1.5 - .66 * ease)
        camera.rotation_euler = (-camera.location).to_track_quat("-Z", "Y").to_euler()
        for field in ("location", "rotation_euler"):
            camera.keyframe_insert(field, frame=i+1)
        for j, ring in enumerate(rings):
            phase = t * math.tau + j * 1.6
            ring.rotation_euler = (1.25 + .53 * math.cos(phase), .3 * j, .84 * math.sin(phase))
            ring.keyframe_insert("rotation_euler", frame=i+1)
    scene.frame_set(1)
    args.out.mkdir(parents=True, exist_ok=True)
    folder = args.out.resolve()
    if args.save:
        project = folder / "studio.blend"
        if project.exists():
            raise FileExistsError(project)
        bpy.ops.wm.save_as_mainfile(filepath=str(project))
    for i in range(args.frames) if args.frame is None else [args.frame]:
        path = folder / f"{i:06d}.png"
        if path.exists():
            raise FileExistsError(path)
        scene.frame_set(i+1)
        r.filepath = str(path)
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
