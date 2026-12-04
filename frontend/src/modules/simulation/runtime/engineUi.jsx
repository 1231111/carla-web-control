import React from 'react';
import { displayEngineText } from './displayEngineText.mjs';

const TEXT_ATTRIBUTES = ['title', 'alt', 'aria-label', 'aria-description', 'placeholder', 'label'];

// Apply neutral wording at a component's presentation boundary, including
// dynamic errors/tooltips. Never rewrite value, key, data, URL or raw objects.
export function engineUi(node) {
  if (typeof node === 'string') return displayEngineText(node);
  if (Array.isArray(node)) return node.map(engineUi);
  if (!React.isValidElement(node)) return node;
  const props = {};
  for (const name of TEXT_ATTRIBUTES) if (typeof node.props[name] === 'string') props[name] = displayEngineText(node.props[name]);
  if (Object.hasOwn(node.props, 'children')) props.children = engineUi(node.props.children);
  return React.cloneElement(node, props);
}
