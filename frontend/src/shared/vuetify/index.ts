import './base.scss';

import { createVuetify, type ThemeDefinition } from 'vuetify';
import {
  VAlert,
  VApp,
  VBtn,
  VProgressCircular,
  VTextField,
} from 'vuetify/components';

const apexDarkTheme: ThemeDefinition = {
  dark: true,
  colors: {
    background: '#0B0F19',
    surface: '#131A29',
    'surface-variant': '#1B2539',
    primary: '#6953DA',
    'on-primary': '#FFFFFF',
    secondary: '#B4ACFF',
    info: '#60A5FA',
    success: '#34D399',
    warning: '#FBBF24',
    error: '#FB7185',
    'on-background': '#F5F7FF',
    'on-surface': '#F5F7FF',
  },
  variables: {
    'border-color': '#2C3951',
    'high-emphasis-opacity': 0.94,
    'medium-emphasis-opacity': 0.72,
    'low-emphasis-opacity': 0.48,
  },
};

/** Shared Vuetify configuration for both the admin and portal entry points. */
export const apexVuetify = createVuetify({
  components: { VAlert, VApp, VBtn, VProgressCircular, VTextField },
  theme: {
    defaultTheme: 'apexDark',
    themes: { apexDark: apexDarkTheme },
  },
  defaults: {
    VBtn: {
      color: 'primary',
      rounded: 'sm',
      minHeight: 44,
      elevation: 0,
    },
    VTextField: {
      color: 'primary',
      variant: 'outlined',
      density: 'comfortable',
      hideDetails: 'auto',
    },
    VAlert: {
      rounded: 'sm',
      density: 'comfortable',
    },
  },
});

export default apexVuetify;
