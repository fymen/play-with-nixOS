description: command: {
  Unit = {
    Description = description;
    PartOf = [ "graphical-session.target" ];
    After = [ "graphical-session-pre.target" ];
  };
  Service = {
    ExecStart = command;
    Restart = "on-failure";
    RestartSec = 2;
  };
  Install.WantedBy = [ "graphical-session.target" ];
}
