import { ScrollViewStyleReset } from 'expo-router/html';
import type { ReactNode } from 'react';
import { colors } from '@/theme/colors';

// This file is web-only and used to configure the root HTML for every
// web page during static rendering.
// The contents of this function only run in Node.js environments and
// do not have access to the DOM or browser APIs.
export default function Root({ children }: { children: ReactNode }) {
  return (
    <html lang="vi">
      <head>
        <meta charSet="utf-8" />
        <title>Harmony Auralis</title>
        <meta httpEquiv="X-UA-Compatible" content="IE=edge" />
        <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, shrink-to-fit=no" />
        <meta name="theme-color" content={colors.background} />
        <link rel="icon" type="image/png" sizes="64x64" href="/images/favicon.png?v=ha3" />
        <link rel="icon" type="image/png" sizes="192x192" href="/images/favicon-192.png?v=ha3" />
        <link rel="shortcut icon" href="/favicon.ico?v=ha3" />
        <link rel="apple-touch-icon" href="/images/favicon-192.png?v=ha3" />
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@400;500;600;700&family=Playfair+Display:ital,wght@0,500;0,600;0,700;1,400;1,500;1,600&display=swap"
          rel="stylesheet"
        />

        {/*
          Disable body scrolling on web. This makes ScrollView components work closer to how they do on native.
          However, body scrolling is often nice to have for mobile web. If you want to enable it, remove this line.
        */}
        <ScrollViewStyleReset />

        {/* Match the app shell before the main stylesheet loads. */}
        <style dangerouslySetInnerHTML={{ __html: shellBackground }} />
        {/* Add any additional <head> elements that you want globally available on web... */}
      </head>
      <body>{children}</body>
    </html>
  );
}

const shellBackground = `html { color-scheme: light; max-width: 100%; overflow-x: clip; } body { background-color: ${colors.background}; max-width: 100%; overflow-x: clip; overscroll-behavior-x: none; }`;
