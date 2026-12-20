import React from 'react';
import {
  AbsoluteFill,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';

export type TripTitleProps = {
  title: string;
  highlight?: string;
  subtitle?: string;
};

export const TripTitle: React.FC<TripTitleProps> = ({
  title,
  highlight = '',
  subtitle = '',
}) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const isPortrait = height > width;

  const enter = spring({
    frame,
    fps,
    config: { damping: 14, stiffness: 120 },
  });

  const translateY = interpolate(enter, [0, 1], [48, 0]);
  const fadeOutStart = Math.max(8, durationInFrames - 6);
  const opacity = interpolate(
    frame,
    [0, 6, fadeOutStart, durationInFrames - 1],
    [0, 1, 1, 0],
    { extrapolateRight: 'clamp' }
  );
  const barWidth = interpolate(enter, [0, 1], [0, isPortrait ? 220 : 280]);

  return (
    <AbsoluteFill
      style={{
        background:
          'radial-gradient(circle at 50% 42%, #232a3a 0%, #111318 72%, #0a0c10 100%)',
        justifyContent: 'center',
        alignItems: 'center',
        fontFamily: 'DejaVu Sans, Arial, sans-serif',
        opacity,
      }}
    >
      <div
        style={{
          transform: `translateY(${translateY}px)`,
          textAlign: 'center',
          padding: isPortrait ? '0 72px' : '0 120px',
        }}
      >
        <div
          style={{
            fontSize: isPortrait ? 86 : 112,
            fontWeight: 800,
            letterSpacing: '0.04em',
            color: '#FFFFFF',
            textShadow: '0 8px 28px rgba(0,0,0,0.65)',
            lineHeight: 1.08,
          }}
        >
          {title}{' '}
          {highlight ? (
            <span style={{ color: '#FFDA46' }}>{highlight}</span>
          ) : null}
        </div>
        <div
          style={{
            height: 8,
            width: barWidth,
            backgroundColor: '#FFDA46',
            margin: '24px auto 20px',
            borderRadius: 4,
          }}
        />
        {subtitle ? (
          <div
            style={{
              fontSize: isPortrait ? 34 : 38,
              fontWeight: 600,
              color: '#D7DCE6',
              letterSpacing: '0.02em',
            }}
          >
            {subtitle}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};
