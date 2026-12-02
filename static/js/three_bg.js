/**
 * Three.js WebGL Ambient Canvas Engine for EPICS SIS.
 * Renders an interconnected 3D academic data-node network and floating
 * glass polyhedra responding to mouse parallax and scroll depth.
 * Features clamped pixel ratio, tab visibility optimization, and prefers-reduced-motion support.
 */

(function () {
  'use strict';

  // Check user preference for reduced motion
  const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const canvas = document.getElementById('threejs-canvas');

  if (!canvas || prefersReducedMotion) {
    if (canvas) canvas.style.display = 'none';
    return;
  }

  // Ensure THREE is loaded from CDN
  if (typeof THREE === 'undefined') {
    console.warn('Three.js CDN not detected; skipping 3D background initialization.');
    return;
  }

  // 1. Scene, Camera, and Renderer setup
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(60, window.innerWidth / window.innerHeight, 0.1, 1000);
  camera.position.z = 80;

  const renderer = new THREE.WebGLRenderer({
    canvas: canvas,
    alpha: true,
    antialias: true,
    powerPreference: 'high-performance'
  });

  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));

  // 2. Academic Polyhedra Group
  const polyGroup = new THREE.Group();
  scene.add(polyGroup);

  const materials = [
    new THREE.MeshStandardMaterial({
      color: 0x2563eb, // Royal Cobalt Blue (#2563EB)
      roughness: 0.2,
      metalness: 0.7,
      wireframe: true,
      transparent: true,
      opacity: 0.35
    }),
    new THREE.MeshStandardMaterial({
      color: 0x0d9488, // Emerald Teal (#0D9488)
      roughness: 0.2,
      metalness: 0.6,
      wireframe: true,
      transparent: true,
      opacity: 0.3
    }),
    new THREE.MeshStandardMaterial({
      color: 0x6366f1, // Indigo (#6366F1)
      roughness: 0.2,
      metalness: 0.7,
      wireframe: true,
      transparent: true,
      opacity: 0.3
    })
  ];

  // Spawn floating mathematical geometric shapes
  const geometries = [
    new THREE.IcosahedronGeometry(6, 0),
    new THREE.TetrahedronGeometry(5, 0),
    new THREE.OctahedronGeometry(7, 0),
    new THREE.DodecahedronGeometry(5, 0)
  ];

  const polyhedra = [];
  const polyCount = 14;

  for (let i = 0; i < polyCount; i++) {
    const geom = geometries[Math.floor(Math.random() * geometries.length)];
    const mat = materials[Math.floor(Math.random() * materials.length)];
    const mesh = new THREE.Mesh(geom, mat);

    mesh.position.x = (Math.random() - 0.5) * 140;
    mesh.position.y = (Math.random() - 0.5) * 100;
    mesh.position.z = (Math.random() - 0.5) * 80 - 10;

    mesh.rotation.x = Math.random() * Math.PI;
    mesh.rotation.y = Math.random() * Math.PI;

    mesh.userData = {
      rotSpeedX: (Math.random() - 0.5) * 0.008,
      rotSpeedY: (Math.random() - 0.5) * 0.008,
      floatSpeed: 0.005 + Math.random() * 0.008,
      floatOffset: Math.random() * Math.PI * 2,
      initialY: mesh.position.y
    };

    polyGroup.add(mesh);
    polyhedra.push(mesh);
  }

  // 3. Ambient Node Network (Particles & Dynamic Connecting Rays)
  const particleCount = 75;
  const particleGeometry = new THREE.BufferGeometry();
  const particlePositions = new Float32Array(particleCount * 3);
  const particleVelocities = [];

  for (let i = 0; i < particleCount; i++) {
    particlePositions[i * 3] = (Math.random() - 0.5) * 160;
    particlePositions[i * 3 + 1] = (Math.random() - 0.5) * 120;
    particlePositions[i * 3 + 2] = (Math.random() - 0.5) * 80;

    particleVelocities.push({
      vx: (Math.random() - 0.5) * 0.04,
      vy: (Math.random() - 0.5) * 0.04,
      vz: (Math.random() - 0.5) * 0.02
    });
  }

  particleGeometry.setAttribute('position', new THREE.BufferAttribute(particlePositions, 3));

  const particleMaterial = new THREE.PointsMaterial({
    color: 0x2563eb, // Royal Cobalt Blue
    size: 2.2,
    transparent: true,
    opacity: 0.6,
    blending: THREE.AdditiveBlending
  });

  const particles = new THREE.Points(particleGeometry, particleMaterial);
  scene.add(particles);

  // 4. Illumination Setup
  const ambientLight = new THREE.AmbientLight(0xffffff, 0.85);
  scene.add(ambientLight);

  const pointLightRoyal = new THREE.PointLight(0x2563eb, 2.0, 200);
  pointLightRoyal.position.set(40, 40, 50);
  scene.add(pointLightRoyal);

  const pointLightTeal = new THREE.PointLight(0x0d9488, 1.8, 200);
  pointLightTeal.position.set(-40, -30, 40);
  scene.add(pointLightTeal);

  // 5. Mouse Parallax & Scroll Depth
  let mouseX = 0;
  let mouseY = 0;
  let targetX = 0;
  let targetY = 0;
  let scrollY = 0;

  window.addEventListener('mousemove', (e) => {
    targetX = (e.clientX / window.innerWidth - 0.5) * 16;
    targetY = (e.clientY / window.innerHeight - 0.5) * 16;
  }, { passive: true });

  window.addEventListener('scroll', () => {
    scrollY = window.scrollY * 0.04;
  }, { passive: true });

  // 6. Window Resize Handler
  window.addEventListener('resize', () => {
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  });

  // 7. Tab Visibility Handling (Pause render loop when hidden)
  let isTabVisible = true;
  document.addEventListener('visibilitychange', () => {
    isTabVisible = !document.hidden;
    if (isTabVisible) {
      lastTime = performance.now();
      requestAnimationFrame(animate);
    }
  });

  // 8. Animation & Render Loop
  let lastTime = performance.now();

  function animate(now) {
    if (!isTabVisible) return;

    requestAnimationFrame(animate);
    const delta = (now - lastTime) * 0.001;
    lastTime = now;

    // Smooth lerping of camera for parallax feel
    mouseX += (targetX - mouseX) * 0.05;
    mouseY += (targetY - mouseY) * 0.05;

    camera.position.x = mouseX;
    camera.position.y = -mouseY - scrollY;
    camera.lookAt(0, -scrollY, 0);

    // Animate Polyhedra
    polyhedra.forEach((mesh) => {
      mesh.rotation.x += mesh.userData.rotSpeedX;
      mesh.rotation.y += mesh.userData.rotSpeedY;
      mesh.position.y = mesh.userData.initialY + Math.sin(now * 0.001 * mesh.userData.floatSpeed + mesh.userData.floatOffset) * 4;
    });

    // Animate Particles
    const positions = particles.geometry.attributes.position.array;
    for (let i = 0; i < particleCount; i++) {
      positions[i * 3] += particleVelocities[i].vx;
      positions[i * 3 + 1] += particleVelocities[i].vy;
      positions[i * 3 + 2] += particleVelocities[i].vz;

      // Bounce boundaries
      if (Math.abs(positions[i * 3]) > 90) particleVelocities[i].vx *= -1;
      if (Math.abs(positions[i * 3 + 1]) > 70) particleVelocities[i].vy *= -1;
      if (Math.abs(positions[i * 3 + 2]) > 50) particleVelocities[i].vz *= -1;
    }
    particles.geometry.attributes.position.needsUpdate = true;

    // Slowly rotate entire node galaxy
    particles.rotation.y += 0.0006;
    polyGroup.rotation.y -= 0.0004;

    renderer.render(scene, camera);
  }

  requestAnimationFrame(animate);
})();
