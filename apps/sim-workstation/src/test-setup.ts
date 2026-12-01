/**
 * src/test-setup.ts — Vitest 全局 setup（P01）。
 * jsdom 缺少浏览器 API，Element Plus 组件（ElTable/ElSlider 等）内部会用到，
 * 在此统一打桩，避免每个测试文件重复处理。
 */

if (typeof window !== 'undefined') {
  // ResizeObserver：ElTable、ElSlider 等内部使用。
  if (typeof window.ResizeObserver === 'undefined') {
    class ResizeObserverStub {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    window.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver
    globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver
  }

  // matchMedia：Element Plus 响应式逻辑内部使用。
  if (typeof window.matchMedia === 'undefined') {
    window.matchMedia = ((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener() {},
      removeListener() {},
      addEventListener() {},
      removeEventListener() {},
      dispatchEvent: () => false,
    })) as unknown as typeof window.matchMedia
  }

  // IntersectionObserver：部分组件内部使用。
  if (typeof window.IntersectionObserver === 'undefined') {
    class IntersectionObserverStub {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    window.IntersectionObserver = IntersectionObserverStub as unknown as typeof IntersectionObserver
    globalThis.IntersectionObserver = IntersectionObserverStub as unknown as typeof IntersectionObserver
  }

  // scrollIntoView / scrollTo：jsdom 未实现，Element Plus 内部可能调用。
  if (typeof window.HTMLElement !== 'undefined' && !window.HTMLElement.prototype.scrollIntoView) {
    window.HTMLElement.prototype.scrollIntoView = () => {}
  }
  if (typeof window.scrollTo === 'undefined') {
    window.scrollTo = () => {}
  }
}
