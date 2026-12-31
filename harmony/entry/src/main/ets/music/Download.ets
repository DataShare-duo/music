import { common } from '@kit.AbilityKit';
import { util } from '@kit.ArkTS';
import { request } from '@kit.BasicServicesKit';
import { fileIo, picker } from '@kit.CoreFileKit';
import { ApiError, MusicApi, ORIGIN } from './Api';

const DOWNLOAD_PATH: string = '/api/song-downloads';
const api: MusicApi = new MusicApi();

interface DownloadInfo { file_name: string; media_type: string; size: number; }
export interface Recording { source: string; source_track_id: string; title: string; artist: string; }
export interface RecordingPage { recordings: Recording[]; has_more: boolean; }

export function downloadableSongs(page: number): Promise<RecordingPage> {
  return api.request<RecordingPage>(DOWNLOAD_PATH + '?page=' + page);
}

function waitForDownload(task: request.DownloadTask): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    const fail = () => reject(new ApiError(503, 'download_failed', '下载中断，请重试'));
    const timeout = setTimeout(fail, 15 * 60 * 1000);
    const finished = () => {
      clearTimeout(timeout);
      resolve();
    };
    const failed = () => {
      clearTimeout(timeout);
      fail();
    };
    task.on('complete', finished);
    task.on('fail', failed);
    task.on('remove', failed);
    void task.getTaskInfo().then((info: request.DownloadInfo) => {
      if (info.status === request.SESSION_SUCCESSFUL) finished();
      else if (info.status === request.SESSION_FAILED) failed();
    }).catch(() => {});
  });
}

export async function saveSong(context: common.UIAbilityContext, source: string, trackId: string): Promise<boolean> {
  const path = DOWNLOAD_PATH + '/' + encodeURIComponent(source) + '/' + encodeURIComponent(trackId);
  const info = await api.request<DownloadInfo>(path + '/info');
  if (!info.file_name || !info.media_type.startsWith('audio/') || info.size <= 0) {
    throw new ApiError(502, 'download_failed', '下载文件信息有误，请重试');
  }
  const filename = 'song-download-' + util.generateRandomUUID(true) + '.tmp';
  const cache = context.cacheDir + '/' + filename;
  let task: request.DownloadTask | undefined;
  try {
    task = await request.downloadFile(context, {
      url: ORIGIN + path,
      filePath: cache,
      header: { 'Accept-Encoding': 'identity' },
      title: info.file_name
    });
    await waitForDownload(task);
    const saved = await fileIo.stat(cache);
    if (saved.size !== info.size) throw new ApiError(502, 'download_failed', '音频文件未下载完整');
    const options = new picker.DocumentSaveOptions();
    options.newFileNames = [info.file_name];
    const targets = await new picker.DocumentViewPicker(context).save(options);
    if (!targets.length) return false;
    const file = await fileIo.open(targets[0], fileIo.OpenMode.READ_WRITE);
    try {
      await fileIo.copyFile(cache, file.fd);
    } catch (_) {
      try { await fileIo.truncate(file.fd, 0); } catch (_) { }
      throw new ApiError(503, 'save_failed', '无法保存文件，请检查可用空间');
    } finally {
      await fileIo.close(file);
    }
    return true;
  } finally {
    try { await task?.delete(); } catch (_) { }
    try { await fileIo.unlink(cache); } catch (_) { }
  }
}
