import { useEffect, useRef, useState } from "react";

export interface OrbitalAgent {
  id: string;
  name: string;
  status: string;
}

interface OrbitalIntelligenceCoreProps {
  className?: string;
  agents?: OrbitalAgent[];
  mode?: "landing" | "auth" | "processing";
  label?: string;
}

export function OrbitalIntelligenceCore({
  className = "",
  agents = [],
  mode = "landing",
  label = "DecisionMind orbital intelligence core",
}: OrbitalIntelligenceCoreProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [unavailable, setUnavailable] = useState(false);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || typeof WebGLRenderingContext === "undefined") {
      setUnavailable(true);
      return;
    }

    let disposed = false;
    let frame = 0;
    let renderer: import("three").WebGLRenderer | undefined;
    let scene: import("three").Scene | undefined;
    let camera: import("three").PerspectiveCamera | undefined;
    let core: import("three").Group | undefined;
    let resizeObserver: ResizeObserver | undefined;
    let cleanup: () => void = () => {};
    let onPointerMove: ((event: PointerEvent) => void) | undefined;
    let onPointerLeave: (() => void) | undefined;
    let onKeyDown: ((event: KeyboardEvent) => void) | undefined;
    let onContextLost: ((event: Event) => void) | undefined;
    let resourcesReleased = false;
    let keyboardRotationX = 0;
    let keyboardRotationY = 0;
    let pointerX = 0;
    let pointerY = 0;
    let targetX = 0;
    let targetY = 0;
    let phase = 0;
    let lastFrameTime = performance.now();

    void import("three")
      .then((THREE) => {
        if (disposed || !hostRef.current) return;

        cleanup = () => {
          if (resourcesReleased) return;
          resourcesReleased = true;
          if (onPointerMove) host.removeEventListener("pointermove", onPointerMove);
          if (onPointerLeave) host.removeEventListener("pointerleave", onPointerLeave);
          if (onKeyDown) host.removeEventListener("keydown", onKeyDown);
          if (onContextLost) {
            renderer?.domElement.removeEventListener(
              "webglcontextlost",
              onContextLost,
            );
          }
          resizeObserver?.disconnect();
          window.cancelAnimationFrame(frame);
          scene?.traverse((object) => {
            if (object instanceof THREE.Mesh || object instanceof THREE.Points) {
              object.geometry.dispose();
              const materials = Array.isArray(object.material)
                ? object.material
                : [object.material];
              materials.forEach((material) => material.dispose());
            }
          });
          renderer?.dispose();
          renderer?.domElement.remove();
        };

        try {
          scene = new THREE.Scene();
          camera = new THREE.PerspectiveCamera(36, 1, 0.1, 100);
          camera.position.set(0, 0, 7.6);
          renderer = new THREE.WebGLRenderer({
            alpha: true,
            antialias: true,
            powerPreference: "low-power",
          });
          renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.7));
          renderer.setClearColor(0x000000, 0);
          hostRef.current.appendChild(renderer.domElement);
          renderer.domElement.setAttribute("aria-hidden", "true");

          core = new THREE.Group();
          scene.add(core);

          const outer = new THREE.Mesh(
            new THREE.IcosahedronGeometry(1.05, 1),
            new THREE.MeshBasicMaterial({
              color: 0x14b8a6,
              wireframe: true,
              transparent: true,
              opacity: 0.8,
            }),
          );
          core.add(outer);

          const inner = new THREE.Mesh(
            new THREE.DodecahedronGeometry(0.39, 0),
            new THREE.MeshStandardMaterial({
              color: 0xe0ae52,
              emissive: 0x5c3b0d,
              metalness: 0.56,
              roughness: 0.36,
              flatShading: true,
            }),
          );
          core.add(inner);
          scene.add(new THREE.AmbientLight(0xffffff, 1.35));
          const keyLight = new THREE.PointLight(0x14b8a6, 9, 20);
          keyLight.position.set(2.5, 2, 4);
          scene.add(keyLight);

          const orbitMaterials = [
            new THREE.MeshBasicMaterial({
              color: 0x14b8a6,
              transparent: true,
              opacity: 0.45,
            }),
            new THREE.MeshBasicMaterial({
              color: 0xe0ae52,
              transparent: true,
              opacity: 0.34,
            }),
            new THREE.MeshBasicMaterial({
              color: 0x65727c,
              transparent: true,
              opacity: 0.7,
            }),
          ];
          const orbitGroups = orbitMaterials.map((material, index) => {
            const orbit = new THREE.Group();
            orbit.rotation.set(
              [0.2, 1.07, 0.62][index],
              [0.2, -0.5, 1.18][index],
              [0.1, 0.6, -0.36][index],
            );
            const ring = new THREE.Mesh(
              new THREE.TorusGeometry([1.37, 1.57, 1.74][index], 0.007, 6, 120),
              material,
            );
            orbit.add(ring);

            const satellite = new THREE.Mesh(
              new THREE.SphereGeometry(index === 1 ? 0.07 : 0.052, 14, 14),
              new THREE.MeshStandardMaterial({
                color: index === 1 ? 0xe0ae52 : 0x5eead4,
                emissive: index === 1 ? 0x5c3b0d : 0x064e48,
                roughness: 0.3,
              }),
            );
            const satelliteTrack = new THREE.Group();
            satellite.position.x = [1.37, 1.57, 1.74][index];
            satelliteTrack.add(satellite);
            orbit.add(satelliteTrack);
            scene?.add(orbit);
            return { orbit, satelliteTrack };
          });

          const particleCount = 180;
          const particlePositions = new Float32Array(particleCount * 3);
          for (let index = 0; index < particleCount; index += 1) {
            particlePositions[index * 3] = (Math.random() - 0.5) * 7.2;
            particlePositions[index * 3 + 1] = (Math.random() - 0.5) * 7.2;
            particlePositions[index * 3 + 2] = (Math.random() - 0.5) * 4 - 1.2;
          }
          const particleGeometry = new THREE.BufferGeometry();
          particleGeometry.setAttribute(
            "position",
            new THREE.BufferAttribute(particlePositions, 3),
          );
          const particles = new THREE.Points(
            particleGeometry,
            new THREE.PointsMaterial({
              color: 0x5eead4,
              size: 0.018,
              transparent: true,
              opacity: 0.58,
              sizeAttenuation: true,
            }),
          );
          scene.add(particles);

          const resize = () => {
            if (!hostRef.current || !renderer || !camera) return;
            const { width, height } = hostRef.current.getBoundingClientRect();
            if (!width || !height) return;
            renderer.setSize(width, height, false);
            camera.aspect = width / height;
            camera.updateProjectionMatrix();
          };
          resizeObserver = new ResizeObserver(resize);
          resizeObserver.observe(host);
          resize();

          const reduceMotion = window.matchMedia(
            "(prefers-reduced-motion: reduce)",
          ).matches;
          const draw = () => {
            if (!scene || !camera || !renderer || disposed) return;
            frame = 0;
            const now = performance.now();
            const delta = Math.min((now - lastFrameTime) / 1000, 0.05);
            lastFrameTime = now;
            const smoothing = reduceMotion ? 1 : 1 - Math.exp(-delta * 5);
            if (!reduceMotion) {
              phase += delta * 0.36;
            }
            pointerX += (targetX - pointerX) * smoothing;
            pointerY += (targetY - pointerY) * smoothing;
            if (core) {
              core.rotation.x +=
                (keyboardRotationX + pointerY * 0.16 - core.rotation.x) *
                smoothing;
              core.rotation.y +=
                (keyboardRotationY + pointerX * 0.2 + phase * 0.16 - core.rotation.y) *
                smoothing;
              if (!reduceMotion) {
                core.rotation.z = Math.sin(phase * 0.42) * 0.035;
              }
            }
            if (!reduceMotion) {
              orbitGroups.forEach(({ orbit, satelliteTrack }, index) => {
                orbit.rotation.z +=
                  [0.09, -0.066, 0.048][index] * delta;
                satelliteTrack.rotation.z = phase * (index % 2 ? -0.55 : 0.7);
              });
              inner.rotation.x += 0.12 * delta;
              inner.rotation.y -= 0.18 * delta;
              particles.rotation.y += 0.0048 * delta;
            }
            renderer.render(scene, camera);
            if (!reduceMotion) {
              frame = window.requestAnimationFrame(draw);
            }
          };

          const scheduleDraw = () => {
            if (!frame) frame = window.requestAnimationFrame(draw);
          };
          onPointerMove = (event: PointerEvent) => {
            const rect = host.getBoundingClientRect();
            if (!rect.width || !rect.height) return;
            targetX = ((event.clientX - rect.left) / rect.width - 0.5) * 2;
            targetY = ((event.clientY - rect.top) / rect.height - 0.5) * 2;
            scheduleDraw();
          };
          onPointerLeave = () => {
            targetX = 0;
            targetY = 0;
            scheduleDraw();
          };
          onKeyDown = (event: KeyboardEvent) => {
            const step = 0.16;
            if (event.key === "ArrowLeft") keyboardRotationY -= step;
            else if (event.key === "ArrowRight") keyboardRotationY += step;
            else if (event.key === "ArrowUp") keyboardRotationX -= step;
            else if (event.key === "ArrowDown") keyboardRotationX += step;
            else if (event.key === "Home") {
              keyboardRotationX = 0;
              keyboardRotationY = 0;
            } else return;
            event.preventDefault();
            scheduleDraw();
          };
          host.addEventListener("pointermove", onPointerMove, { passive: true });
          host.addEventListener("pointerleave", onPointerLeave);
          host.addEventListener("keydown", onKeyDown);
          onContextLost = (event) => {
            event.preventDefault();
            cleanup();
            if (!disposed) setUnavailable(true);
          };
          renderer.domElement.addEventListener(
            "webglcontextlost",
            onContextLost,
            { once: true },
          );
          draw();
        } catch {
          cleanup();
          if (!disposed) setUnavailable(true);
        }
      })
      .catch(() => {
        if (!disposed) setUnavailable(true);
      });

    return () => {
      disposed = true;
      cleanup();
    };
  }, []);

  return (
    <div
      ref={hostRef}
      role="group"
      aria-label={label}
      aria-description={
        unavailable
          ? undefined
          : "Move the pointer over the hub to change its orientation. Use arrow keys to rotate, or Home to reset."
      }
      tabIndex={unavailable ? -1 : 0}
      data-core-mode={mode}
      className={`orbital-core relative isolate aspect-square w-full cursor-default touch-pan-y overflow-hidden rounded-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-teal-300 ${className}`}
    >
      <div aria-hidden="true" className="orbital-core-glow absolute inset-0" />
      {unavailable && (
        <>
          <div aria-hidden="true" className="orbital-fallback absolute inset-0">
            <span className="orbital-fallback-ring orbital-fallback-ring-one" />
            <span className="orbital-fallback-ring orbital-fallback-ring-two" />
            <span className="orbital-fallback-ring orbital-fallback-ring-three" />
            <span className="orbital-fallback-core" />
          </div>
          <span className="sr-only">3D rendering is unavailable in this browser.</span>
        </>
      )}
      {agents.slice(0, 6).map((agent, index) => (
        <span
          key={agent.id}
          className={`orbital-agent orbital-agent-${index + 1}`}
          title={`${agent.name}: ${agent.status}`}
          data-status={agent.status.toUpperCase()}
        >
          <span className="orbital-agent-dot" />
          <span>{agent.name}</span>
          <span className="sr-only"> — {agent.status}</span>
        </span>
      ))}
    </div>
  );
}
