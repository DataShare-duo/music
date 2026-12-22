import { expect, it } from 'vitest'
import { readShareCode, shareCode, type SavedSong } from './desktop-songs'

it('shares only stable song identity and reads both desktop and mini program song parameters', () => {
  const song: SavedSong = {
    source: 'qq',
    source_track_id: 'abc_1',
    title: '歌曲 & 乐章 🌿',
    artist: '歌手',
    album: '专辑',
    cover_url: 'https://example.test/private-cover',
    duration: 240,
  }
  const code = shareCode(song)
  const expected = { ...song, cover_url: '', album: '', duration: 0 }
  expect(readShareCode('听见音乐\n' + code)).toEqual(expected)
  expect(readShareCode(code.replace('tingjian://song', '/pages/song/index'))).toEqual(expected)
  expect(readShareCode(code.replace('tingjian://song', 'https://music-share.bot.cd/song'))).toEqual(
    expected,
  )
  expect(code).not.toContain('example.test')
  expect(readShareCode('tingjian://song?s=unknown&t=1&q=test')).toBeNull()
  expect(readShareCode('tingjian://song?s=qq&t=../other&q=test')).toBeNull()
})
