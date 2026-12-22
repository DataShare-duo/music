import { AbilityConstant, UIAbility, Want } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { music } from '../music/Music';

export default class EntryAbility extends UIAbility {
  onCreate(want: Want, _launch: AbilityConstant.LaunchParam): void {
    music.initialize(this.context);
    music.receive(want.uri ?? '');
  }

  onNewWant(want: Want, _launch: AbilityConstant.LaunchParam): void {
    music.receive(want.uri ?? '');
  }

  onWindowStageCreate(stage: window.WindowStage): void {
    void stage.loadContent('pages/Index');
  }

  onForeground(): void {
    music.view.foreground = true;
    void music.loadProfile().catch(() => {});
  }
  onBackground(): void { music.view.foreground = false; }
  onDestroy(): void { void music.close(); }
}
