<template>
  <!-- Bespoke Snap2CAD precision SVG iconography (24x24 geometric grid, dual-tone craft) -->

  <!-- Brand Mark: Optical viewfinder brackets framing an isometric CAD prism -->
  <svg v-if="name === 'brand'" viewBox="0 0 28 28" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M4.5 9V6.8C4.5 5.53 5.53 4.5 6.8 4.5H9" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity="0.55" />
    <path d="M23.5 9V6.8C23.5 5.53 22.47 4.5 21.2 4.5H19" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity="0.55" />
    <path d="M4.5 19V21.2C4.5 22.47 5.53 23.5 6.8 23.5H9" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity="0.55" />
    <path d="M23.5 19V21.2C23.5 22.47 22.47 23.5 21.2 23.5H19" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity="0.55" />
    <path d="M14 7.5L20 10.95L14 14.4L8 10.95L14 7.5Z" fill="currentColor" fill-opacity="0.24" />
    <path d="M8 10.95L14 14.4V20.8L8 17.35V10.95Z" fill="currentColor" fill-opacity="0.11" />
    <path
      d="M14 7.5L20 10.95V17.35L14 20.8L8 17.35V10.95L14 7.5Z"
      stroke="currentColor"
      stroke-width="1.65"
      stroke-linejoin="round"
    />
    <path d="M14 14.4V20.8M14 14.4L20 10.95M14 14.4L8 10.95" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" />
  </svg>

  <!-- Optical Viewfinder Lens (Spatial Capture / 随身智拍) -->
  <svg v-else-if="name === 'viewfinder'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M3.75 8.25V6.25C3.75 4.87 4.87 3.75 6.25 3.75H8.25" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" />
    <path d="M20.25 8.25V6.25C20.25 4.87 19.13 3.75 17.75 3.75H15.75" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" />
    <path d="M3.75 15.75V17.75C3.75 19.13 4.87 20.25 6.25 20.25H8.25" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" />
    <path d="M20.25 15.75V17.75C20.25 19.13 19.13 20.25 17.75 20.25H15.75" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" />
    <circle cx="12" cy="12" r="4.35" fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-width="1.6" />
    <circle cx="12" cy="12" r="1.45" fill="currentColor" />
  </svg>

  <!-- Precision Optical Shutter (Take Photo button) -->
  <svg v-else-if="name === 'shutter'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <circle cx="12" cy="12" r="8.25" stroke="currentColor" stroke-width="1.65" />
    <circle cx="12" cy="12" r="4.25" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.5" />
    <path d="M12 3.75V6.2M12 17.8V20.25M3.75 12H6.2M17.8 12H20.25" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" opacity="0.7" />
  </svg>

  <!-- Layered Photo Gallery -->
  <svg v-else-if="name === 'gallery'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <rect x="3.5" y="5" width="17" height="14" rx="3" fill="currentColor" fill-opacity="0.08" stroke="currentColor" stroke-width="1.6" />
    <circle cx="9" cy="9.5" r="1.35" fill="currentColor" />
    <path d="M4.5 16.5L9.2 12.3C9.8 11.78 10.7 11.82 11.25 12.38L13.4 14.55L15.45 12.7C16.05 12.16 16.95 12.18 17.52 12.75L19.8 15.1" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" />
  </svg>

  <!-- Isometric Parametric Solid Assembly (My Assets / 我的资产) -->
  <svg v-else-if="name === 'assets'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M12 3.5L19.25 7.65L12 11.8L4.75 7.65L12 3.5Z" fill="currentColor" fill-opacity="0.2" />
    <path d="M4.75 7.65L12 11.8V20.2L4.75 16.05V7.65Z" fill="currentColor" fill-opacity="0.08" />
    <path d="M12 3.5L19.25 7.65V16.05L12 20.2L4.75 16.05V7.65L12 3.5Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" />
    <path d="M12 11.8V20.2M12 11.8L19.25 7.65M12 11.8L4.75 7.65" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" />
    <circle cx="12" cy="11.8" r="1.1" fill="currentColor" />
  </svg>

  <!-- Parametric Synthesis CTA Icon (Wireframe solid + precision AI spark) -->
  <svg v-else-if="name === 'synthesize'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M10.5 5.2L16.8 8.8L10.5 12.4L4.2 8.8L10.5 5.2Z" fill="currentColor" fill-opacity="0.22" />
    <path d="M10.5 5.2L16.8 8.8V16L10.5 19.6L4.2 16V8.8L10.5 5.2Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" />
    <path d="M10.5 12.4V19.6M10.5 12.4L16.8 8.8M10.5 12.4L4.2 8.8" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" opacity="0.8" />
    <path d="M19.2 3L19.85 4.85L21.7 5.5L19.85 6.15L19.2 8L18.55 6.15L16.7 5.5L18.55 4.85L19.2 3Z" fill="currentColor" />
  </svg>

  <!-- Four-View Orthographic Projection Grid -->
  <svg v-else-if="name === 'ortho'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <rect x="3.75" y="3.75" width="7.25" height="7.25" rx="1.8" fill="currentColor" fill-opacity="0.2" stroke="currentColor" stroke-width="1.55" />
    <rect x="13" y="3.75" width="7.25" height="7.25" rx="1.8" stroke="currentColor" stroke-width="1.55" />
    <rect x="3.75" y="13" width="7.25" height="7.25" rx="1.8" stroke="currentColor" stroke-width="1.55" />
    <rect x="13" y="13" width="7.25" height="7.25" rx="1.8" stroke="currentColor" stroke-width="1.55" />
  </svg>

  <!-- Split Reference Compare (原图对比) -->
  <svg v-else-if="name === 'compare'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <rect x="3.75" y="4.75" width="16.5" height="14.5" rx="2.75" stroke="currentColor" stroke-width="1.55" />
    <path d="M12 4.75H6.5C4.98 4.75 3.75 5.98 3.75 7.5V16.5C3.75 18.02 4.98 19.25 6.5 19.25H12V4.75Z" fill="currentColor" fill-opacity="0.18" />
    <path d="M12 2.75V21.25" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" />
  </svg>

  <!-- 3D Orbital Camera Reset -->
  <svg v-else-if="name === 'orbit-reset'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M4.8 11.5C5.1 7.6 8.3 4.6 12.2 4.6C15.1 4.6 17.6 6.2 18.8 8.6" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
    <path d="M19.2 12.5C18.9 16.4 15.7 19.4 11.8 19.4C8.9 19.4 6.4 17.8 5.2 15.4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
    <path d="M19.3 5.6V8.85H16.05" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
    <circle cx="12" cy="12" r="2.1" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.5" />
  </svg>

  <!-- AI Prompt / Natural Language Edit -->
  <svg v-else-if="name === 'prompt'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path
      d="M5.5 5.25H18.5C19.6 5.25 20.5 6.15 20.5 7.25V15C20.5 16.1 19.6 17 18.5 17H9.6L5.8 19.8C5.3 20.17 4.6 19.82 4.6 19.2V17H5.5C4.4 17 3.5 16.1 3.5 15V7.25C3.5 6.15 4.4 5.25 5.5 5.25Z"
      fill="currentColor"
      fill-opacity="0.08"
      stroke="currentColor"
      stroke-width="1.55"
      stroke-linejoin="round"
    />
    <path d="M12 8.2L12.7 10.1L14.6 10.8L12.7 11.5L12 13.4L11.3 11.5L9.4 10.8L11.3 10.1L12 8.2Z" fill="currentColor" />
  </svg>

  <!-- Parametric Caliper / Sliders -->
  <svg v-else-if="name === 'sliders'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M4 7H8.5M13.5 7H20" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
    <circle cx="11" cy="7" r="2.3" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.55" />
    <path d="M4 12H13.5M18.5 12H20" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
    <circle cx="16" cy="12" r="2.3" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.55" />
    <path d="M4 17H7M12 17H20" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
    <circle cx="9.5" cy="17" r="2.3" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.55" />
  </svg>

  <!-- Parametric Script / Code -->
  <svg v-else-if="name === 'code'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M8.5 7.5L4 12L8.5 16.5" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" />
    <path d="M15.5 7.5L20 12L15.5 16.5" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" />
    <path d="M13.6 5.8L10.4 18.2" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" opacity="0.65" />
  </svg>

  <!-- Export Package -->
  <svg v-else-if="name === 'export'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M12 4.25V14.5" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" />
    <path d="M8.25 8L12 4.25L15.75 8" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" />
    <path d="M4.75 14.5V17.25C4.75 18.63 5.87 19.75 7.25 19.75H16.75C18.13 19.75 19.25 18.63 19.25 17.25V14.5" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" />
  </svg>

  <!-- Service / System Settings Hex Node -->
  <svg v-else-if="name === 'settings'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path
      d="M12 3.6L19.1 7.7V16.3L12 20.4L4.9 16.3V7.7L12 3.6Z"
      fill="currentColor"
      fill-opacity="0.08"
      stroke="currentColor"
      stroke-width="1.55"
      stroke-linejoin="round"
    />
    <circle cx="12" cy="12" r="2.75" stroke="currentColor" stroke-width="1.55" />
  </svg>

  <!-- Dimensions Caliper -->
  <svg v-else-if="name === 'dimensions'" viewBox="0 0 24 24" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M4.5 16.5L16.5 4.5L19.5 7.5L7.5 19.5L4.5 16.5Z" fill="currentColor" fill-opacity="0.1" stroke="currentColor" stroke-width="1.55" stroke-linejoin="round" />
    <path d="M13.5 7.5L15 9M10.8 10.2L12.3 11.7M8.1 12.9L9.6 14.4" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" />
  </svg>

  <!-- Miniature Isometric CAD Illustration: Phone Stand -->
  <svg v-else-if="name === 'sample-stand'" viewBox="0 0 44 44" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M18 9L32 13.5L26 30.5L12 26L18 9Z" fill="currentColor" fill-opacity="0.14" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round" />
    <path d="M12 26L26 30.5L32.5 27.5L29 26.2" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" />
    <path d="M12 26L9.5 29.8L23.5 34.5L26 30.5" fill="currentColor" fill-opacity="0.08" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round" />
    <path d="M9.5 29.8L10.4 26.8L13.5 27.8" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" />
    <path d="M19.8 19.5L23.4 20.7L21.9 25L18.3 23.8L19.8 19.5Z" fill="#FFFFFF" stroke="currentColor" stroke-width="1.15" stroke-linejoin="round" />
    <path d="M29.4 21L33 27.2" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" opacity="0.7" />
  </svg>

  <!-- Miniature Isometric CAD Illustration: Portable Cup -->
  <svg v-else-if="name === 'sample-cup'" viewBox="0 0 44 44" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M13 11.5L15.4 33C15.6 34.8 18.5 36.2 22 36.2C25.5 36.2 28.4 34.8 28.6 33L31 11.5" fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round" />
    <ellipse cx="22" cy="11.5" rx="9" ry="3.4" fill="currentColor" fill-opacity="0.2" stroke="currentColor" stroke-width="1.35" />
    <ellipse cx="22" cy="11.5" rx="6.5" ry="2.2" fill="#FFFFFF" stroke="currentColor" stroke-width="1.1" opacity="0.85" />
    <path d="M13.5 16.5C15.4 18 18.5 18.8 22 18.8C25.5 18.8 28.6 18 30.5 16.5" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" opacity="0.7" />
  </svg>

  <!-- Miniature Isometric CAD Illustration: L-Bracket -->
  <svg v-else-if="name === 'sample-bracket'" viewBox="0 0 44 44" fill="none" v-bind="$attrs" aria-hidden="true">
    <path d="M13 10.5L24.5 7.5V22L13 25V10.5Z" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round" />
    <path d="M13 25L24.5 22L34.5 28.2L23 31.5L13 25Z" fill="currentColor" fill-opacity="0.1" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round" />
    <path d="M13 25V27.6L23 34L34.5 30.7V28.2" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" />
    <path d="M19 16.5L19 23.5L26 26.2L19 16.5Z" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round" />
    <circle cx="16.5" cy="14" r="1.25" fill="#FFFFFF" stroke="currentColor" stroke-width="1.05" />
    <circle cx="21.5" cy="12.6" r="1.25" fill="#FFFFFF" stroke="currentColor" stroke-width="1.05" />
    <circle cx="23.5" cy="28.3" r="1.2" fill="#FFFFFF" stroke="currentColor" stroke-width="1.05" />
  </svg>
</template>

<script setup>
defineProps({
  name: {
    type: String,
    required: true,
  },
})
</script>
