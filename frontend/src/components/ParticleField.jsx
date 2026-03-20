import { useEffect, useRef } from 'react'
import * as THREE from 'three'

export default function ParticleField() {
  const mountRef = useRef(null)

  useEffect(() => {
    const mount = mountRef.current
    const w = mount.clientWidth
    const h = mount.clientHeight

    // Scene
    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(60, w / h, 0.1, 1000)
    camera.position.z = 30

    const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true })
    renderer.setSize(w, h)
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.setClearColor(0x000000, 0)
    mount.appendChild(renderer.domElement)

    // Particles
    const count = 180
    const positions = new Float32Array(count * 3)
    const connections = []

    const pts = []
    for (let i = 0; i < count; i++) {
      const x = (Math.random() - 0.5) * 80
      const y = (Math.random() - 0.5) * 60
      const z = (Math.random() - 0.5) * 40
      positions[i * 3]     = x
      positions[i * 3 + 1] = y
      positions[i * 3 + 2] = z
      pts.push(new THREE.Vector3(x, y, z))
    }

    // Node dots
    const geo = new THREE.BufferGeometry()
    geo.setAttribute('position', new THREE.BufferAttribute(positions, 3))
    const mat = new THREE.PointsMaterial({
      color: 0x38bdf8,
      size: 0.18,
      transparent: true,
      opacity: 0.6,
    })
    const points = new THREE.Points(geo, mat)
    scene.add(points)

    // Connection lines between nearby nodes
    const lineMat = new THREE.LineBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.08,
    })
    const threshold = 14
    for (let i = 0; i < count; i++) {
      for (let j = i + 1; j < count; j++) {
        if (pts[i].distanceTo(pts[j]) < threshold) {
          const lineGeo = new THREE.BufferGeometry().setFromPoints([pts[i], pts[j]])
          const line = new THREE.Line(lineGeo, lineMat)
          scene.add(line)
          connections.push(line)
        }
      }
    }

    // Subtle mouse parallax
    let mouseX = 0, mouseY = 0
    const onMouseMove = (e) => {
      mouseX = (e.clientX / window.innerWidth - 0.5) * 2
      mouseY = (e.clientY / window.innerHeight - 0.5) * 2
    }
    window.addEventListener('mousemove', onMouseMove)

    // Resize
    const onResize = () => {
      const w2 = mount.clientWidth
      const h2 = mount.clientHeight
      camera.aspect = w2 / h2
      camera.updateProjectionMatrix()
      renderer.setSize(w2, h2)
    }
    window.addEventListener('resize', onResize)

    // Animation loop
    let frameId
    const animate = () => {
      frameId = requestAnimationFrame(animate)
      const t = Date.now() * 0.0001

      points.rotation.y = t * 0.3 + mouseX * 0.08
      points.rotation.x = t * 0.1 + mouseY * 0.04

      connections.forEach((line, i) => {
        line.rotation.y = t * 0.3 + mouseX * 0.08
        line.rotation.x = t * 0.1 + mouseY * 0.04
      })

      renderer.render(scene, camera)
    }
    animate()

    return () => {
      cancelAnimationFrame(frameId)
      window.removeEventListener('mousemove', onMouseMove)
      window.removeEventListener('resize', onResize)
      renderer.dispose()
      if (mount.contains(renderer.domElement)) {
        mount.removeChild(renderer.domElement)
      }
    }
  }, [])

  return (
    <div
      ref={mountRef}
      className="fixed inset-0 pointer-events-none"
      style={{ zIndex: 0 }}
    />
  )
}
