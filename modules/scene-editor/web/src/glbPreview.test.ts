import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import * as THREE from 'three'
import { hideCollisionNodes } from './glbPreview'

function mesh(name: string) {
  const node = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial())
  node.name = name
  return node
}

describe('hideCollisionNodes (Web GLB preview)', () => {
  it('hides collision* nodes at any depth and keeps the model visible', () => {
    const root = new THREE.Group()
    const body = mesh('body'), wheel = mesh('wheel_front_left')
    const collisionBody = mesh('collision_body'), collisionCapsule = mesh('collision_capsule')
    const nested = new THREE.Group(); nested.name = 'vehicle'
    nested.add(wheel, collisionCapsule)
    root.add(body, collisionBody, nested)

    expect(hideCollisionNodes(root)).toEqual(['collision_body', 'collision_capsule'])
    expect(collisionBody.visible).toBe(false)
    expect(collisionCapsule.visible).toBe(false)
    expect(body.visible).toBe(true)
    expect(wheel.visible).toBe(true)
    expect(nested.visible).toBe(true)
    expect(root.visible).toBe(true)
  })

  it('retains the GLB scene graph: nodes and geometry are not removed', () => {
    const root = new THREE.Group()
    const collisionBody = mesh('collision_body')
    const child = mesh('inner'); collisionBody.add(child)
    root.add(mesh('body'), collisionBody)

    hideCollisionNodes(root)
    expect(root.children).toHaveLength(2)
    expect(root.getObjectByName('collision_body')).toBe(collisionBody)
    expect(collisionBody.geometry).toBeInstanceOf(THREE.BoxGeometry)
    expect(collisionBody.children).toEqual([child])
  })

  it('only matches the collision prefix, not names merely containing it', () => {
    const root = new THREE.Group()
    const names = ['body_collision', 'Collision_body', 'collider', 'body']
    names.forEach(name => root.add(mesh(name)))
    expect(hideCollisionNodes(root)).toEqual([])
    root.children.forEach(node => expect(node.visible).toBe(true))
  })

  it('is wired into every GLTFLoader preview path', () => {
    for (const file of ['ModelingWorkbench.vue', 'CandidatePreview.vue', 'assetPreviewModel.ts']) {
      const source = readFileSync(new URL(file, import.meta.url), 'utf8')
      expect(source, file).toContain('GLTFLoader')
      expect(source, file).toContain('hideCollisionNodes(')
    }
  })
})
