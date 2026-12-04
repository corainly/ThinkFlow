// 启思 ThinkFlow 桌面壳
//
// 只做三件事：解出内嵌的 Python 后端、把它拉起来、开一个 WebView2 窗口指向它。
// 界面本身还是 web/ 那套，和浏览器里跑的完全一样，所以这里不需要任何前端构建。
package main

import (
	_ "embed"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"syscall"
	"time"

	"github.com/wailsapp/wails/v3/pkg/application"
)

//go:embed sidecar/thinkflow-server.exe
var sidecarBin []byte

//go:embed icon.ico
var iconICO []byte

const startPort = 8765

var proc *exec.Cmd

func main() {
	logf := newLogger()

	port, err := freePort(startPort)
	if err != nil {
		logf("找不到可用端口: %v", err)
		fatal(err)
	}

	exe, err := extractSidecar(logf)
	if err != nil {
		logf("释放后端失败: %v", err)
		fatal(err)
	}

	proc = exec.Command(exe)
	proc.Env = append(os.Environ(), "THINKFLOW_PORT="+strconv.Itoa(port))
	proc.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000} // 不弹黑窗
	if err := proc.Start(); err != nil {
		logf("启动后端失败: %v", err)
		fatal(err)
	}
	defer stopSidecar()

	url := fmt.Sprintf("http://127.0.0.1:%d", port)
	logf("后端端口 %d，等待就绪…", port)
	if !waitHTTP(url, 60*time.Second) {
		logf("后端 60 秒内没有响应")
		fatal(fmt.Errorf("后端启动超时"))
	}
	logf("后端就绪，打开窗口")

	app := application.New(application.Options{
		Name:        "ThinkFlow",
		Description: "启思 · 学科问题求解",
	})

	// 初始尺寸按主屏「工作区」算（已扣掉任务栏），避免小屏 / 高分屏上开出去
	w, h := fitToScreen(app)
	logf("窗口尺寸 %dx%d", w, h)

	app.Window.NewWithOptions(application.WebviewWindowOptions{
		Title:           "启思 ThinkFlow",
		URL:             url,
		Width:           w,
		Height:          h,
		MinWidth:        840,
		MinHeight:       560,
		Icon:            iconICO,
		InitialPosition: application.WindowCentered,
	})

	if err := app.Run(); err != nil {
		logf("窗口退出: %v", err)
	}
}

// fitToScreen 依据主屏可用区域算初始尺寸：先保证不超出屏幕，再尽量够大。
func fitToScreen(app *application.App) (int, int) {
	const wantW, wantH = 1160, 720
	const margin = 80 // 四周留白，别贴着任务栏和屏幕边缘

	w, h := wantW, wantH

	screen := app.Screen.GetPrimary()
	if screen == nil {
		return w, h
	}

	wa := screen.WorkArea
	if wa.Width > 200 {
		if max := wa.Width - margin; w > max {
			w = max
		}
	}
	if wa.Height > 200 {
		if max := wa.Height - margin; h > max {
			h = max
		}
	}

	// 屏幕极小时不再往下压，否则内容没法看
	if w < 840 {
		w = 840
	}
	if h < 560 {
		h = 560
	}
	return w, h
}

// freePort 从 start 开始找一个能绑的端口，避免和用户已经开着的服务撞车
func freePort(start int) (int, error) {
	for p := start; p < start+40; p++ {
		l, err := net.Listen("tcp", "127.0.0.1:"+strconv.Itoa(p))
		if err == nil {
			l.Close()
			return p, nil
		}
	}
	return 0, fmt.Errorf("%d-%d 都被占用", start, start+39)
}

// extractSidecar 把内嵌的后端写出来。同名同大小就复用，避免每次启动都写几十兆。
func extractSidecar(logf func(string, ...any)) (string, error) {
	dir, err := os.UserCacheDir()
	if err != nil {
		return "", err
	}
	dir = filepath.Join(dir, "ThinkFlow")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return "", err
	}
	exe := filepath.Join(dir, "thinkflow-server.exe")

	if st, err := os.Stat(exe); err == nil && st.Size() == int64(len(sidecarBin)) {
		return exe, nil
	}
	logf("释放后端到 %s", exe)
	if err := os.WriteFile(exe, sidecarBin, 0o755); err != nil {
		return "", err
	}
	return exe, nil
}

func waitHTTP(url string, timeout time.Duration) bool {
	deadline := time.Now().Add(timeout)
	client := &http.Client{Timeout: 2 * time.Second}
	for time.Now().Before(deadline) {
		resp, err := client.Get(url + "/")
		if err == nil {
			resp.Body.Close()
			if resp.StatusCode < 500 {
				return true
			}
		}
		time.Sleep(250 * time.Millisecond)
	}
	return false
}

func stopSidecar() {
	if proc == nil || proc.Process == nil {
		return
	}
	// 后端是 Python 冻成的单文件 exe，杀进程树才干净
	kill := exec.Command("taskkill", "/PID", strconv.Itoa(proc.Process.Pid), "/T", "/F")
	kill.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	_ = kill.Run()
}

func newLogger() func(string, ...any) {
	dir, err := os.UserCacheDir()
	if err != nil {
		return func(string, ...any) {}
	}
	dir = filepath.Join(dir, "ThinkFlow")
	_ = os.MkdirAll(dir, 0o755)
	path := filepath.Join(dir, "desktop.log")
	return func(format string, args ...any) {
		f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
		if err != nil {
			return
		}
		defer f.Close()
		fmt.Fprintf(f, time.Now().Format("2006-01-02 15:04:05")+" "+format+"\n", args...)
	}
}

func fatal(err error) {
	os.Exit(1)
}
