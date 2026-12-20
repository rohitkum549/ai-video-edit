import React from 'react';
import { Composition } from 'remotion';
import { TripTitle, TripTitleProps } from './TripTitle';

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="TripTitle"
        component={TripTitle}
        durationInFrames={30}
        fps={30}
        width={1920}
        height={1080}
        defaultProps={{
          title: 'TRIP STUDIO',
          highlight: 'READY',
          subtitle: 'Reusable local motion graphics',
        } satisfies TripTitleProps}
      />
      <Composition
        id="TripTitlePortrait"
        component={TripTitle}
        durationInFrames={60}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={{
          title: 'TRIP STUDIO',
          highlight: 'REEL',
          subtitle: '9:16 motion card',
        } satisfies TripTitleProps}
      />
    </>
  );
};
