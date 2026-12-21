// Offline M3 turn recorder. Publish only after checking every decoded frame.
#import <AVFoundation/AVFoundation.h>

#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

namespace
{
struct Clip
{
	int width, height, count, fps;
	size_t pixels() const { return size_t(width)*height; }
	CMTime time(int frame) const { return CMTimeMake(frame, fps); }
};

bool number(const char* text, int& value, int lo, int hi)
{
	const char* end = text + strlen(text);
	auto result = std::from_chars(text, end, value);
	return result.ec == std::errc{} && result.ptr == end && value >= lo && value <= hi;
}

bool waitFor(dispatch_semaphore_t event)
{
	return dispatch_semaphore_wait(event, dispatch_time(DISPATCH_TIME_NOW, 60*NSEC_PER_SEC)) == 0;
}

bool encode(FILE* raw, NSURL* url, Clip clip)
{
	NSError* error = nil;
	AVAssetWriter* writer = [AVAssetWriter assetWriterWithURL:url fileType:AVFileTypeMPEG4 error:&error];
	if (!writer)
	{
		fprintf(stderr, "%s\n", error.localizedDescription.UTF8String);
		return false;
	}
	writer.movieTimeScale = 600*clip.fps;
	NSDictionary* color = @{
		AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2,
		AVVideoTransferFunctionKey: AVVideoTransferFunction_IEC_sRGB,
		AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2,
	};
	NSDictionary* settings = @{
		AVVideoCodecKey: AVVideoCodecTypeH264,
		AVVideoWidthKey: @(clip.width),
		AVVideoHeightKey: @(clip.height),
		AVVideoColorPropertiesKey: color,
		AVVideoCompressionPropertiesKey: @{
			AVVideoAverageBitRateKey: @16000000,
			AVVideoExpectedSourceFrameRateKey: @(clip.fps),
			AVVideoMaxKeyFrameIntervalKey: @(clip.fps),
			AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel,
		},
	};
	AVAssetWriterInput* input = [AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeVideo
		outputSettings:settings];
	input.mediaTimeScale = writer.movieTimeScale;
	NSDictionary* format = @{
		(id)kCVPixelBufferPixelFormatTypeKey: @(kCVPixelFormatType_32BGRA),
		(id)kCVPixelBufferWidthKey: @(clip.width),
		(id)kCVPixelBufferHeightKey: @(clip.height),
	};
	auto adaptor = [AVAssetWriterInputPixelBufferAdaptor assetWriterInputPixelBufferAdaptorWithAssetWriterInput:input
		sourcePixelBufferAttributes:format];
	if (![writer canAddInput:input])
		return false;
	[writer addInput:input];
	if (![writer startWriting])
		return false;
	[writer startSessionAtSourceTime:kCMTimeZero];
	for (int i = 0; i < clip.count; ++i)
	@autoreleasepool
	{
		for (int n = 0; !input.readyForMoreMediaData; ++n)
		{
			if (writer.status != AVAssetWriterStatusWriting || n >= 30000)
				return false;
			usleep(1000);
		}
		CVPixelBufferRef buffer = nullptr;
		if (!adaptor.pixelBufferPool
		|| CVPixelBufferPoolCreatePixelBuffer(nullptr, adaptor.pixelBufferPool, &buffer) != kCVReturnSuccess)
			return false;
		bool ok = CVPixelBufferLockBaseAddress(buffer, 0) == kCVReturnSuccess;
		if (ok)
		{
			auto row = static_cast<uint8_t*>(CVPixelBufferGetBaseAddress(buffer));
			for (int y = 0; ok && y < clip.height; ++y)
			{
				ok = fread(row, 4, clip.width, raw) == size_t(clip.width);
				for (int x = 0; ok && x < clip.width; ++x)
					ok = row[4*x+3] == 255;
				row += CVPixelBufferGetBytesPerRow(buffer);
			}
			CVPixelBufferUnlockBaseAddress(buffer, 0);
		}
		CVBufferSetAttachment(buffer, kCVImageBufferColorPrimariesKey,
			kCVImageBufferColorPrimaries_ITU_R_709_2, kCVAttachmentMode_ShouldPropagate);
		CVBufferSetAttachment(buffer, kCVImageBufferTransferFunctionKey,
			kCVImageBufferTransferFunction_sRGB, kCVAttachmentMode_ShouldPropagate);
		ok = ok && [adaptor appendPixelBuffer:buffer withPresentationTime:clip.time(i)];
		CVPixelBufferRelease(buffer);
		if (!ok)
		{
			[writer cancelWriting];
			return false;
		}
	}
	[writer endSessionAtSourceTime:clip.time(clip.count)];
	[input markAsFinished];
	auto done = dispatch_semaphore_create(0);
	[writer finishWritingWithCompletionHandler:^{ dispatch_semaphore_signal(done); }];
	return waitFor(done) && writer.status == AVAssetWriterStatusCompleted;
}

struct Quality
{
	double sum = 0, squares = 0, worst = 0;
	int peak = 0;

	bool compare(CVPixelBufferRef buffer, const uint8_t* src, Clip clip)
	{
		if (!buffer || CVPixelBufferGetPixelFormatType(buffer) != kCVPixelFormatType_32BGRA
		|| CVPixelBufferGetWidth(buffer) != size_t(clip.width)
		|| CVPixelBufferGetHeight(buffer) != size_t(clip.height)
		|| CVPixelBufferLockBaseAddress(buffer, kCVPixelBufferLock_ReadOnly) != kCVReturnSuccess)
			return false;
		auto row = static_cast<const uint8_t*>(CVPixelBufferGetBaseAddress(buffer));
		uint64_t error = 0, energy = 0;
		for (int y = 0; y < clip.height; ++y)
		{
			for (int x = 0; x < clip.width; ++x, src += 4)
			for (int c = 0; c < 3; ++c)
			{
				const int diff = std::abs(src[c] - row[4*x+c]);
				peak = std::max(peak, diff);
				error += diff;
				energy += diff*diff;
			}
			row += CVPixelBufferGetBytesPerRow(buffer);
		}
		CVPixelBufferUnlockBaseAddress(buffer, kCVPixelBufferLock_ReadOnly);
		sum += error;
		squares += energy;
		worst = std::max(worst, error/(3.0*clip.pixels()));
		// Allow local chroma subsampling errors at hard edges. Gate every frame.
		return worst <= 6 && energy <= 3*clip.pixels()*12*12;
	}
};

bool verify(FILE* raw, NSURL* url, Clip clip, Quality& quality)
{
	AVURLAsset* asset = [AVURLAsset URLAssetWithURL:url options:@{AVURLAssetPreferPreciseDurationAndTimingKey:@YES}];
	auto loaded = dispatch_semaphore_create(0);
	__block AVAssetTrack* track = nil;
	[asset loadTracksWithMediaType:AVMediaTypeVideo completionHandler:^(NSArray<AVAssetTrack*>* tracks, NSError*) {
		if (tracks.count == 1)
			track = tracks.firstObject;
		dispatch_semaphore_signal(loaded);
	}];
	if (!waitFor(loaded) || !track || !CGAffineTransformIsIdentity(track.preferredTransform)
	|| !CGSizeEqualToSize(track.naturalSize, CGSizeMake(clip.width, clip.height))
	|| CMTimeCompare(asset.duration, clip.time(clip.count))
	|| CMTimeCompare(track.timeRange.start, kCMTimeZero)
	|| CMTimeCompare(track.timeRange.duration, clip.time(clip.count)))
		return false;
	auto reader = [AVAssetReader assetReaderWithAsset:asset error:nil];
	auto output = [AVAssetReaderTrackOutput assetReaderTrackOutputWithTrack:track
		outputSettings:@{(id)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_32BGRA)}];
	output.alwaysCopiesSampleData = NO;
	if (![reader canAddOutput:output])
		return false;
	[reader addOutput:output];
	if (![reader startReading])
		return false;
	std::vector<uint8_t> src(clip.pixels()*4);
	int i = 0;
	while (true)
	@autoreleasepool
	{
		CMSampleBufferRef sample = [output copyNextSampleBuffer];
		if (!sample)
			break;
		bool ok = i < clip.count && !CMTimeCompare(CMSampleBufferGetPresentationTimeStamp(sample), clip.time(i))
			&& fread(src.data(), 1, src.size(), raw) == src.size()
			&& quality.compare(CMSampleBufferGetImageBuffer(sample), src.data(), clip);
		CFRelease(sample);
		if (!ok)
		{
			fprintf(stderr, "Frame %d rejected, worst MAE %.3f\n", i, quality.worst);
			return false;
		}
		++i;
	}
	return i == clip.count && reader.status == AVAssetReaderStatusCompleted;
}
}

int main(int argc, char** argv)
{
	@autoreleasepool
	{
		Clip clip{};
		struct stat info{};
		if (argc != 7 || !number(argv[3], clip.width, 128, 4096) || !number(argv[4], clip.height, 128, 4096)
		|| (clip.width | clip.height) % 2 || !number(argv[5], clip.count, 1, 10000)
		|| !number(argv[6], clip.fps, 1, 60) || lstat(argv[2], &info) == 0 || errno != ENOENT)
		{
			fprintf(stderr, "Usage: movie input.bgra new.mp4 even-width even-height frames fps\n");
			return 2;
		}
		FILE* raw = fopen(argv[1], "rb");
		if (!raw || fstat(fileno(raw), &info) || !S_ISREG(info.st_mode)
		|| info.st_size != off_t(clip.pixels()*4*clip.count))
		{
			fprintf(stderr, "Expected exact packed BGRA frame data\n");
			return 2;
		}
		NSURL* target = [NSURL fileURLWithPath:@(argv[2])];
		NSURL* temp = [target.URLByDeletingLastPathComponent URLByAppendingPathComponent:[NSUUID.UUID.UUIDString stringByAppendingPathExtension:@"mp4"]];
		Quality quality;
		bool ok = encode(raw, temp, clip) && !fseek(raw, 0, SEEK_SET)
			&& verify(raw, temp, clip, quality) && !stat(temp.fileSystemRepresentation, &info)
			&& !link(temp.fileSystemRepresentation, argv[2]);
		fclose(raw);
		unlink(temp.fileSystemRepresentation);
		if (!ok)
		{
			fprintf(stderr, "Encoding, verification or publication failed\n");
			return 1;
		}
		const double samples = 3.0*clip.pixels()*clip.count;
		NSDictionary* report = @{
			@"width": @(clip.width), @"height": @(clip.height), @"frames": @(clip.count),
			@"fps": @(clip.fps), @"duration_seconds": @(double(clip.count)/clip.fps),
			@"bytes": @(info.st_size), @"mean_abs_error": @(quality.sum/samples),
			@"rmse": @(std::sqrt(quality.squares/samples)), @"worst_frame_mae": @(quality.worst),
			@"max_abs_error": @(quality.peak),
		};
		NSData* json = [NSJSONSerialization dataWithJSONObject:report options:0 error:nil];
		fwrite(json.bytes, 1, json.length, stdout);
		putchar('\n');
		return 0;
	}
}
