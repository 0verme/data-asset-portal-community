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
  return (
    <img
      src={resolveBrandingAssetUrl(failed ? DEFAULT_LOGO_URL : src)}
      alt={alt}
      className={className}
      onError={() => setFailed(true)}
    />
  );
}
