// @zodal/ui's saved-view store, bundled once into a classic script that sets
// window.ZodalViewState (the page has no build step). Only what the page uses is exported.
export { createViewStateStore } from '@zodal/ui';
export { defineCollection } from '@zodal/core';
// the collection's schema is a zod object: the bundle's own zod, not a second copy
export { z } from 'zod';
