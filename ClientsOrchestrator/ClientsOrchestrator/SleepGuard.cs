using System.Runtime.InteropServices;

namespace ClientsOrchestrator;

using System.Runtime.InteropServices;

public sealed class SleepGuard : IDisposable
{
    [DllImport("kernel32.dll")]
    static extern uint SetThreadExecutionState(uint flags);

    const uint ES_CONTINUOUS      = 0x80000000;
    const uint ES_SYSTEM_REQUIRED = 0x00000001;

    readonly ManualResetEventSlim _stop = new();
    readonly Thread _thread;

    public SleepGuard()
    {
        _thread = new Thread(() =>
        {
            SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED);
            _stop.Wait();
            SetThreadExecutionState(ES_CONTINUOUS);
        }) { IsBackground = true };
        _thread.Start();
    }

    public void Dispose()
    {
        _stop.Set();
        _thread.Join();
    }
}