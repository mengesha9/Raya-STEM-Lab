import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

export const PIECE_COLORS = ['#ffd23f', '#ff6b6b', '#4dabf7', '#3ddc84', '#c084fc', '#ff9f43', '#22d3ee', '#f472b6'];

function loadGeometry(url) {
  return new Promise((resolve, reject) => new STLLoader().load(url, resolve, undefined, reject));
}

/**
 * Orbitable 3D preview.
 * models: [{ url, color, name }] - one entry for a single model, several for an assembly.
 * hidden: names of pieces to hide.
 */
export default function StlViewer({ models, hidden = [] }) {
  const holderRef = useRef(null);
  const threeRef = useRef(null);
  const [message, setMessage] = useState('');
  const [dims, setDims] = useState('');

  // Create the renderer once.
  useEffect(() => {
    const holder = holderRef.current;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(window.devicePixelRatio);
    holder.append(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#0b1736');
    scene.add(new THREE.HemisphereLight(0xffffff, 0x334466, 1.6));
    const sun = new THREE.DirectionalLight(0xffffff, 2);
    sun.position.set(1, 2, 1.5);
    scene.add(sun);

    const camera = new THREE.PerspectiveCamera(45, 4 / 3, 0.1, 5000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;

    const resize = () => {
      const w = holder.clientWidth;
      const h = holder.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(holder);
    resize();
    renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });

    threeRef.current = { scene, camera, controls, model: null, meshes: {} };
    return () => {
      observer.disconnect();
      renderer.setAnimationLoop(null);
      controls.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      threeRef.current = null;
    };
  }, []);

  // Load the models whenever the set of files changes.
  const key = (models || []).map((m) => m.url).join('|');
  useEffect(() => {
    const three = threeRef.current;
    if (!three) return undefined;
    const { scene, camera, controls } = three;
    let cancelled = false;

    if (three.model) {
      scene.remove(three.model);
      three.model.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
      three.model = null;
      three.meshes = {};
    }
    setDims('');
    if (!models?.length) {
      setMessage('No 3D model yet. Fix the code and press Recompile.');
      return undefined;
    }
    setMessage('Building your model…');

    Promise.all(models.map((m) => loadGeometry(m.url)))
      .then((geometries) => {
        if (cancelled) { geometries.forEach((g) => g.dispose()); return; }

        // Pieces keep their positions relative to each other; the whole set is centred.
        const box = new THREE.Box3();
        geometries.forEach((g) => { g.computeBoundingBox(); box.union(g.boundingBox); });
        const size = box.getSize(new THREE.Vector3());
        const centre = box.getCenter(new THREE.Vector3());

        const upright = new THREE.Group(); // OpenSCAD is Z-up, Three.js is Y-up
        const meshes = {};
        geometries.forEach((g, i) => {
          g.translate(-centre.x, -centre.y, -centre.z);
          g.computeVertexNormals();
          const mesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({
            color: models[i].color || PIECE_COLORS[0], metalness: 0.1, roughness: 0.55,
          }));
          meshes[models[i].name ?? i] = mesh;
          upright.add(mesh);
        });
        upright.rotation.x = -Math.PI / 2;

        const span = Math.max(size.x, size.y, size.z);
        const cells = Math.ceil((span * 2) / 10);
        const grid = new THREE.GridHelper(cells * 10, cells, 0x6f86c9, 0x2b3c6e);
        grid.position.y = -size.z / 2;

        const model = new THREE.Group();
        model.add(upright, grid);
        scene.add(model);
        three.model = model;
        three.meshes = meshes;
        three.applyHidden?.();

        camera.position.set(span * 1.3, span * 1.1, span * 1.6);
        controls.target.set(0, 0, 0);
        controls.update();

        const mm = (n) => Number(n.toFixed(1));
        setMessage('');
        setDims(`Size: ${mm(size.x)} × ${mm(size.y)} × ${mm(size.z)} mm`);
      })
      .catch(() => { if (!cancelled) setMessage('I could not load the 3D model.'); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  // Show or hide pieces without reloading anything.
  const hiddenKey = hidden.join('|');
  useEffect(() => {
    const three = threeRef.current;
    if (!three) return;
    three.applyHidden = () => {
      for (const [name, mesh] of Object.entries(three.meshes)) mesh.visible = !hidden.includes(name);
    };
    three.applyHidden();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hiddenKey]);

  return (
    <>
      <div className="viewer">
        {/* Three.js owns this node's contents, so React must render nothing inside it. */}
        <div className="viewerCanvas" ref={holderRef} />
        {message ? <div className="viewerMsg">{message}</div> : null}
      </div>
      <p className="dims">{dims}</p>
    </>
  );
}
