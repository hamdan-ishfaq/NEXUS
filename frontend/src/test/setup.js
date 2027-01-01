import { afterEach } from 'vitest'
import { cleanup } from '@testing-library/react'

// jsdom does not implement scrolling; the components only call it for layout.
window.scrollTo = () => {}

afterEach(() => {
  cleanup()
})
