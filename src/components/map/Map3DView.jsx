import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { useApp } from '../../context/AppContext';

export default function Map3DView({ onOpenBookingModal }) {
  const {
    plots,
    layouts,
    activeLayoutId,
    setActiveLayoutId,
    setSelectedPlotId,
    setActiveModule,
    setMapMode
  } = useApp();

  const mountRef = useRef(null);

  const currentLayout = layouts.find((l) => l.id === activeLayoutId) || layouts[0];
  const layoutPlots = (plots || []).filter((p) => p && currentLayout?.id && p.layoutId === currentLayout.id);

  const [selected3DPlot, setSelected3DPlot] = useState(layoutPlots[0] || plots[0] || null);
  const [cameraMode, setCameraMode] = useState('perspective'); // 'perspective' | 'orthographic'

  useEffect(() => {
    if (layoutPlots && layoutPlots.length > 0) {
      if (!selected3DPlot || !layoutPlots.some((p) => p.id === selected3DPlot.id)) {
        setSelected3DPlot(layoutPlots[0]);
      }
    } else {
      setSelected3DPlot(null);
    }
  }, [activeLayoutId, layoutPlots.length]);

  const formatCurrency = (val) =>
    `₹${(val || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    const width = container.clientWidth;
    const height = container.clientHeight || 550;

    const rawInfra = currentLayout?.infrastructureGeometry || currentLayout?.infrastructure_geometry;
    const currentInfra = typeof rawInfra === 'string'
      ? (() => { try { return JSON.parse(rawInfra); } catch (_) { return {}; } })()
      : (rawInfra || {});

    // Compute dynamic center & span from plot + infrastructure geometries
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    const expandCoords = (coords) => {
      if (coords && Array.isArray(coords)) {
        coords.forEach(([x, y]) => {
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        });
      }
    };
    layoutPlots.forEach((p) => expandCoords(p.polygonGeometry));
    (currentInfra.roads || []).forEach((r) => expandCoords(r.coordinates));
    (currentInfra.openSpaces || []).forEach((o) => expandCoords(o.coordinates));
    (currentInfra.roadBoundaries || []).forEach((rb) => expandCoords(rb.coordinates));
    if (currentInfra.siteBoundary?.coordinates) expandCoords(currentInfra.siteBoundary.coordinates);

    const centerX = isFinite(minX) ? (minX + maxX) / 2 : 450;
    const centerY = isFinite(minY) ? (minY + maxY) / 2 : 300;
    const spanX = isFinite(minX) ? maxX - minX : 800;
    const spanY = isFinite(minY) ? maxY - minY : 600;
    const maxSpan = Math.max(spanX, spanY, 400);
    const scaleFactor = 0.18;

    // 1. Scene & Camera Setup
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x001229); // Deep Sky Navy
    scene.fog = new THREE.FogExp2(0x001229, 0.003);

    let camera;
    if (cameraMode === 'orthographic') {
      const aspect = width / height;
      const frustumSize = maxSpan * 0.35;
      camera = new THREE.OrthographicCamera(
        (-frustumSize * aspect) / 2, (frustumSize * aspect) / 2,
        frustumSize / 2, -frustumSize / 2,
        1, 2000
      );
      camera.position.set(0, maxSpan * 0.5, 0);
      camera.lookAt(0, 0, 0);
    } else {
      camera = new THREE.PerspectiveCamera(45, width / height, 1, 2000);
      camera.position.set(0, maxSpan * 0.22, maxSpan * 0.3);
      camera.lookAt(0, 0, 0);
    }

    // 2. WebGL Renderer
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setSize(width, height);
    renderer.setPixelRatio(window.devicePixelRatio);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    container.innerHTML = '';
    container.appendChild(renderer.domElement);

    // 3. Lighting
    const ambientLight = new THREE.AmbientLight(0xffffff, 0.75);
    scene.add(ambientLight);

    const dirLight = new THREE.DirectionalLight(0xfffaed, 1.3);
    dirLight.position.set(maxSpan * 0.3, maxSpan * 0.5, maxSpan * 0.3);
    dirLight.castShadow = true;
    dirLight.shadow.mapSize.width = 2048;
    dirLight.shadow.mapSize.height = 2048;
    scene.add(dirLight);

    const pointLight = new THREE.PointLight(0xa67c27, 2.5, maxSpan * 1.5);
    pointLight.position.set(0, maxSpan * 0.3, 0);
    scene.add(pointLight);

    // 4. Ground Grid Terrain & Baseboard
    const gridHelper = new THREE.GridHelper(maxSpan * scaleFactor * 2.2, 50, 0xa67c27, 0x1e3a5f);
    gridHelper.position.y = -0.1;
    scene.add(gridHelper);

    const planeGeo = new THREE.PlaneGeometry(maxSpan * scaleFactor * 3, maxSpan * scaleFactor * 3);
    const planeMat = new THREE.MeshStandardMaterial({
      color: 0x011c3b,
      roughness: 0.8,
      metalness: 0.2,
    });
    const planeMesh = new THREE.Mesh(planeGeo, planeMat);
    planeMesh.rotation.x = -Math.PI / 2;
    planeMesh.position.y = -0.2;
    planeMesh.receiveShadow = true;
    scene.add(planeMesh);

    // 4b. Ground-level 3D Extracted Infrastructure (Roads, Open Spaces, Site & Road Boundaries)
    const buildShapeFromItem = (item) => {
      const coords = item?.coordinates || item?.polygonGeometry || [];
      if (coords.length < 3) return null;
      const shape = new THREE.Shape();
      coords.forEach(([px, py], idx) => {
        const wx = (px - centerX) * scaleFactor;
        const wz = (py - centerY) * scaleFactor;
        if (idx === 0) shape.moveTo(wx, wz);
        else shape.lineTo(wx, wz);
      });
      if (Array.isArray(item.interiors)) {
        item.interiors.forEach((holeRing) => {
          if (!Array.isArray(holeRing) || holeRing.length < 3) return;
          const hole = new THREE.Path();
          holeRing.forEach(([hx, hy], idx) => {
            const wx = (hx - centerX) * scaleFactor;
            const wz = (hy - centerY) * scaleFactor;
            if (idx === 0) hole.moveTo(wx, wz);
            else hole.lineTo(wx, wz);
          });
          shape.holes.push(hole);
        });
      }
      return shape;
    };

    (currentInfra.roads || []).forEach((road) => {
      const shape = buildShapeFromItem(road);
      if (!shape) return;
      const geom = new THREE.ExtrudeGeometry(shape, { depth: 0.15, bevelEnabled: false });
      geom.rotateX(Math.PI / 2);
      const mat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.85, metalness: 0.1 });
      const mesh = new THREE.Mesh(geom, mat);
      mesh.position.y = 0.02;
      mesh.receiveShadow = true;
      scene.add(mesh);
    });

    (currentInfra.openSpaces || []).forEach((space) => {
      const shape = buildShapeFromItem(space);
      if (!shape) return;
      const geom = new THREE.ExtrudeGeometry(shape, { depth: 0.2, bevelEnabled: false });
      geom.rotateX(Math.PI / 2);
      const mat = new THREE.MeshStandardMaterial({ color: 0x16a34a, roughness: 0.75, metalness: 0.05 });
      const mesh = new THREE.Mesh(geom, mat);
      mesh.position.y = 0.01;
      mesh.receiveShadow = true;
      scene.add(mesh);
    });

    (currentInfra.roadBoundaries || []).forEach((rb) => {
      const pts = (rb.coordinates || []).map(([px, py]) => new THREE.Vector3((px - centerX) * scaleFactor, 0.2, (py - centerY) * scaleFactor));
      if (pts.length < 2) return;
      const lineGeo = new THREE.BufferGeometry().setFromPoints(pts);
      const lineMat = new THREE.LineBasicMaterial({ color: 0x94a3b8 });
      scene.add(new THREE.Line(lineGeo, lineMat));
    });

    if (currentInfra.siteBoundary?.coordinates?.length >= 3) {
      const pts = currentInfra.siteBoundary.coordinates.map(([px, py]) => new THREE.Vector3((px - centerX) * scaleFactor, 0.25, (py - centerY) * scaleFactor));
      const lineGeo = new THREE.BufferGeometry().setFromPoints(pts);
      const lineMat = new THREE.LineBasicMaterial({ color: 0xf59e0b });
      scene.add(new THREE.LineLoop(lineGeo, lineMat));
    }

    // 5. Build 3D Plot Extrusions using EXACT 2D Polygon Coordinates!
    const plotMeshes = [];

    layoutPlots.forEach((plot) => {
      const coords = plot.polygonGeometry || [];
      if (!coords || coords.length < 3) return;

      // Create 2D Three.js Shape centered at origin
      const shape = new THREE.Shape();
      coords.forEach(([px, py], idx) => {
        const wx = (px - centerX) * scaleFactor;
        const wz = (py - centerY) * scaleFactor;
        if (idx === 0) shape.moveTo(wx, wz);
        else shape.lineTo(wx, wz);
      });

      const plotHeight = plot.status === 'Sold' ? 6 : plot.status === 'Booked' ? 4 : 2.5;

      const extrudeSettings = {
        depth: plotHeight,
        bevelEnabled: true,
        bevelSegments: 2,
        steps: 1,
        bevelSize: 0.2,
        bevelThickness: 0.2
      };

      const geometry = new THREE.ExtrudeGeometry(shape, extrudeSettings);
      geometry.rotateX(Math.PI / 2); // Lay flat on ground XZ plane

      let colorHex = 0x10b981; // Available Emerald
      if (plot.status === 'Booked') colorHex = 0xf59e0b; // Booked Amber
      if (plot.status === 'Sold') colorHex = 0x3b82f6; // Sold Blue

      const material = new THREE.MeshStandardMaterial({
        color: colorHex,
        roughness: 0.35,
        metalness: 0.3,
        emissive: colorHex,
        emissiveIntensity: 0.2,
      });

      const mesh = new THREE.Mesh(geometry, material);
      mesh.position.y = 0;
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      mesh.userData = { plot };

      scene.add(mesh);
      plotMeshes.push(mesh);
    });

    // 6. Interactive Raycasting for 3D Mesh Selection
    const raycaster = new THREE.Raycaster();
    const mouse = new THREE.Vector2();

    const handlePointerDown = (event) => {
      const rect = renderer.domElement.getBoundingClientRect();
      mouse.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      mouse.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;

      raycaster.setFromCamera(mouse, camera);
      const intersects = raycaster.intersectObjects(plotMeshes);

      if (intersects.length > 0) {
        const clickedPlot = intersects[0].object.userData.plot;
        setSelected3DPlot(clickedPlot);
      }
    };

    renderer.domElement.addEventListener('pointerdown', handlePointerDown);

    // 7. Orbit Camera Rotation
    let isDragging = false;
    let previousMousePosition = { x: 0, y: 0 };

    const onMouseDown = (e) => {
      isDragging = true;
      previousMousePosition = { x: e.clientX, y: e.clientY };
    };

    const onMouseMove = (e) => {
      if (!isDragging) return;

      const deltaMove = {
        x: e.clientX - previousMousePosition.x,
        y: e.clientY - previousMousePosition.y,
      };

      scene.rotation.y += (deltaMove.x * Math.PI) / 180 * 0.5;
      previousMousePosition = { x: e.clientX, y: e.clientY };
    };

    const onMouseUp = () => {
      isDragging = false;
    };

    renderer.domElement.addEventListener('mousedown', onMouseDown);
    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);

    // 8. Animation Loop (Stable render without auto-spin)
    let animationFrameId;
    const animate = () => {
      animationFrameId = requestAnimationFrame(animate);
      renderer.render(scene, camera);
    };

    animate();

    return () => {
      cancelAnimationFrame(animationFrameId);
      renderer.domElement.removeEventListener('pointerdown', handlePointerDown);
      renderer.domElement.removeEventListener('mousedown', onMouseDown);
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
      if (container.contains(renderer.domElement)) {
        container.removeChild(renderer.domElement);
      }
    };
  }, [layoutPlots, cameraMode]);

  const handleOpenDetails = (plotId) => {
    setSelectedPlotId(plotId);
    setActiveModule('Plot Details');
  };

  return (
    <div className="p-6 lg:p-10 max-w-[1440px] mx-auto space-y-6 animate-in fade-in duration-300">
      {/* Header Bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white p-6 rounded-xl border border-[#E5E9EB] shadow-xs">
        <div>
          <div className="flex items-center gap-2">
            <span className="material-symbols-outlined text-purple-700">view_in_ar</span>
            <h2 className="text-xl font-bold text-[#001B3A]">3D Spatial Vector Extrusion GIS Viewer</h2>
          </div>
          <p className="text-xs text-gray-500 mt-0.5">
            Three.js spatial terrain extruded directly from verified 2D plot polygon geometry. Drag mouse to orbit.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center bg-gray-100 p-1 rounded-lg border border-gray-200">
            <button
              onClick={() => setCameraMode('perspective')}
              className={`px-3 py-1 text-xs font-bold rounded-md transition-all ${
                cameraMode === 'perspective'
                  ? 'bg-[#001B3A] text-white shadow-xs'
                  : 'text-gray-600 hover:text-gray-900'
              }`}
            >
              Perspective 3D
            </button>
            <button
              onClick={() => setCameraMode('orthographic')}
              className={`px-3 py-1 text-xs font-bold rounded-md transition-all ${
                cameraMode === 'orthographic'
                  ? 'bg-[#001B3A] text-white shadow-xs'
                  : 'text-gray-600 hover:text-gray-900'
              }`}
            >
              Orthographic Blueprint
            </button>
          </div>
          <div className="flex items-center gap-2 bg-gray-50 p-1.5 rounded-lg border">
            <span className="text-xs font-bold text-gray-500 px-2">Layout:</span>
            <select
              value={activeLayoutId}
              onChange={(e) => setActiveLayoutId(e.target.value)}
              className="bg-white border rounded px-2.5 py-1 text-xs font-bold text-[#001B3A] outline-none"
            >
              {layouts.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.name}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-1 bg-gray-100 p-1 rounded-lg">
            <button
              onClick={() => setMapMode('2D View')}
              className="px-3.5 py-1.5 rounded-md text-xs font-bold text-gray-600 hover:text-[#001B3A]"
            >
              2D Vector Layout
            </button>
            <button
              onClick={() => setMapMode('3D View')}
              className="px-3.5 py-1.5 rounded-md text-xs font-bold bg-[#001B3A] text-white shadow-xs"
            >
              3D Spatial Viewer
            </button>
          </div>
        </div>
      </div>

      {/* 3D WebGL Canvas Container Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* WebGL Canvas */}
        <div className="lg:col-span-2 bg-[#001229] rounded-xl border border-gray-800 shadow-2xl relative overflow-hidden h-[550px] flex flex-col justify-between">
          <div ref={mountRef} className="w-full h-full cursor-grab active:cursor-grabbing" />

          {/* Controls Overlay */}
          <div className="absolute top-4 left-4 bg-black/70 backdrop-blur-md px-3 py-1.5 rounded text-[10px] text-amber-300 font-mono tracking-wider border border-white/10">
            Synchronized Extrusions • Click Mesh to Inspect • Mouse Drag to Orbit 3D Camera
          </div>
        </div>

        {/* Selected Plot Drawer Overlay */}
        <div className="bg-white rounded-xl border border-[#E5E9EB] p-6 shadow-xs flex flex-col justify-between">
          {selected3DPlot ? (
            <div className="space-y-4">
              <div className="flex justify-between items-center border-b pb-3">
                <div>
                  <span className="text-[10px] font-bold uppercase tracking-wider text-purple-700">
                    3D Spatial Extruded Plot
                  </span>
                  <h3 className="text-xl font-black text-[#001B3A]">
                    Plot {selected3DPlot.plotNumber}
                  </h3>
                </div>
                <span
                  className={`status-tag ${
                    selected3DPlot.status === 'Available'
                      ? 'status-success'
                      : selected3DPlot.status === 'Booked'
                      ? 'status-pending'
                      : 'status-drafting bg-blue-100 text-blue-800'
                  }`}
                >
                  {selected3DPlot.status}
                </span>
              </div>

              <div className="space-y-2 text-xs bg-gray-50 p-4 rounded-xl border">
                <div className="flex justify-between">
                  <span className="text-gray-500">Project / Layout:</span>
                  <span className="font-bold text-[#001B3A]">{selected3DPlot.project}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-gray-500">Facing & Road:</span>
                  <span className="font-bold text-[#001B3A]">{selected3DPlot.facing || 'East'} • {selected3DPlot.facingRoadWidth || 30}ft Road</span>
                </div>
                <div className="flex justify-between bg-amber-50 p-2 rounded border border-amber-200">
                  <span className="text-amber-900 font-bold">PDF Length × Width:</span>
                  <span className="font-mono font-extrabold text-[#001B3A] text-sm">{selected3DPlot.length} × {selected3DPlot.width} ft</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-gray-500">Plot Extruded Area:</span>
                  <span className="font-bold text-emerald-800 text-sm">{selected3DPlot.area} sq.ft</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-gray-500">Valuation:</span>
                  <span className="font-bold text-[#001B3A]">{formatCurrency(selected3DPlot.valuation)}</span>
                </div>
                <div className="flex justify-between border-t pt-2">
                  <span className="text-gray-500">Owner / Customer:</span>
                  <span className="font-bold text-gray-800">{selected3DPlot.customerName || '— Unassigned —'}</span>
                </div>
              </div>

              <div className="space-y-2 pt-2">
                <button
                  onClick={() => handleOpenDetails(selected3DPlot.id)}
                  className="w-full py-2 bg-[#001B3A] hover:bg-[#002652] text-white font-bold text-xs rounded-lg flex items-center justify-center gap-2 shadow-xs"
                >
                  <span className="material-symbols-outlined text-[16px]">visibility</span>
                  <span>View Details & Verification</span>
                </button>

                {selected3DPlot.status === 'Available' && (
                  <button
                    onClick={() => onOpenBookingModal(selected3DPlot)}
                    className="w-full py-2 bg-[#A67C27] hover:bg-[#8e681e] text-white font-bold text-xs rounded-lg flex items-center justify-center gap-2 shadow-xs"
                  >
                    <span className="material-symbols-outlined text-[16px]">bookmark_add</span>
                    <span>Book Plot Now</span>
                  </button>
                )}
              </div>
            </div>
          ) : (
            <div className="p-10 text-center text-gray-400 text-xs">
              Click any 3D plot extrusion block to view spatial specs.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
