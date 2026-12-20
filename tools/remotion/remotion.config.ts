import { Config } from '@remotion/cli/config';

Config.setVideoImageFormat('jpeg');
Config.setOverwriteOutput(true);
// Keep concurrency at 1 for 7.6 GiB RAM / Intel i5-8350U stability
Config.setConcurrency(1);
