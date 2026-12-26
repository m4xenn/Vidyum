using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;

internal static class VidyumUpdateHost
{
    private static int Main(string[] args)
    {
        if (args.Length != 1 || (args[0] != "Check" && args[0] != "Register" && args[0] != "Unregister"))
            return 2;

        string directory = AppDomain.CurrentDomain.BaseDirectory;
        string script = Path.Combine(directory, "app-update.ps1");
        string powershell = Path.Combine(
            Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");

        var start = new ProcessStartInfo
        {
            FileName = powershell,
            Arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + script + "\" " + args[0],
            WorkingDirectory = directory,
            UseShellExecute = false,
            CreateNoWindow = true
        };

        try
        {
            using (Process child = Process.Start(start))
            {
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Win32Exception)
        {
            return 3;
        }
    }
}
