import React from 'react';
import { DEFAULT_LOGO_URL, resolveBrandingAssetUrl } from '../api/branding.ts';

export interface BrandLogoProps {
  src: string;
  alt: string;
  className?: string | undefined;
}

export function BrandLogo({ src, alt, className }: BrandLogoProps): React.ReactElement {
  const [failed, setFailed] = React.useState(false);
  React.useEffect(() => setFailed(false), [src]);
  const useBundledLogo = failed || src === DEFAULT_LOGO_URL;
  const imageUrl = useBundledLogo ? '/brand/logo-96.png' : src;
  return (
    <img
      src={resolveBrandingAssetUrl(imageUrl)}
      alt={alt}
      className={className}
      onError={() => setFailed(true)}
    />
  );
}
